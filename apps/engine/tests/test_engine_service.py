from fastapi.testclient import TestClient
from decimal import Decimal
from datetime import datetime, timezone
from types import SimpleNamespace
import json
import re
import hashlib
import pytest

import engine_service


def _normalize_public_test_url(url):
    raw = (url or "").strip()
    if raw.startswith(("http://", "https://")):
        return raw
    return f"https://{raw}"


@pytest.fixture
def credits_not_enforced(monkeypatch):
    """An instance that turned credit enforcement off.

    Enforcement is on by default. Tests of an action's own payload, which use
    fakes without credit storage, opt out with this fixture; the enforced
    paths have their own tests.
    """

    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", False, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", False, raising=False)


class _FakeResponse:
    def __init__(self, data=None):
        self.data = data


class _FakeTable:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        self._op = None
        self._payload = None
        self._filters = {}
        self._not_null_fields = set()
        self._neq_filters = {}
        self._or_filter = None
        self._order_key = None
        self._order_desc = False
        self._limit = None
        self._gte_filters = {}
        self._single = False
        self._range = None

    def select(self, _fields):
        self._op = "select"
        return self

    @property
    def not_(self):
        return _FakeNegatedFilter(self)

    def eq(self, key, value):
        self._filters[key] = value
        return self

    def neq(self, key, value):
        self._neq_filters[key] = value
        return self

    def or_(self, filters):
        self._or_filter = filters
        return self

    def gte(self, key, value):
        self._gte_filters[key] = value
        return self

    def in_(self, key, values):
        self._filters[key] = set(values)
        return self

    def order(self, key, desc=False):
        self._order_key = key
        self._order_desc = desc
        return self

    def limit(self, value):
        self._limit = value
        return self

    def range(self, start, end):
        self._range = (start, end)
        return self

    def single(self):
        self._single = True
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def execute(self):
        if self.name == "tests" and self._op == "select":
            rows = []
            for row in self.client.tests.values():
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items()):
                    rows.append(dict(row))
            if self._order_key:
                rows.sort(key=lambda row: row.get(self._order_key) or "", reverse=self._order_desc)
            if self._limit is not None:
                rows = rows[: self._limit]
            if self._single:
                return _FakeResponse(rows[0] if rows else None)
            return _FakeResponse(rows)

        if self.name == "tests" and self._op == "update":
            for test_id, row in self.client.tests.items():
                if all(row.get(key) == value for key, value in self._filters.items()):
                    updated = dict(row)
                    updated.update(self._payload)
                    self.client.tests[test_id] = updated
                    return _FakeResponse(dict(updated))
            return _FakeResponse(None)

        if self.name == "runs" and self._op == "select":
            rows = [dict(row) for row in self.client.runs]
            rows = [
                row for row in rows
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items())
            ]
            rows = [
                row for row in rows
                if all((row.get(key) or "") >= value for key, value in self._gte_filters.items())
            ]
            for field in self._not_null_fields:
                rows = [row for row in rows if row.get(field) is not None]
            if self._order_key:
                rows.sort(key=lambda row: row.get(self._order_key) or "", reverse=self._order_desc)
            if self._limit is not None:
                rows = rows[: self._limit]
            return _FakeResponse(rows)

        if self.name == "runs" and self._op == "insert":
            row = dict(self._payload)
            self.client.run_inserts.append(row)
            self.client.runs.append(row)
            return _FakeResponse(row)

        if self.name == "runs" and self._op == "update":
            updated_rows = []
            for idx, row in enumerate(self.client.runs):
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items()):
                    updated = dict(row)
                    updated.update(self._payload)
                    self.client.runs[idx] = updated
                    updated_rows.append(dict(updated))
            return _FakeResponse(updated_rows)

        if self.name == "visibility_probes" and self._op == "select":
            rows = [dict(row) for row in self.client.visibility_probes]
            rows = [
                row
                for row in rows
                if all(
                    (row.get(key) in value)
                    if isinstance(value, set)
                    else (row.get(key) == value)
                    for key, value in self._filters.items()
                )
            ]
            rows = [
                row
                for row in rows
                if all(
                    (row.get(key) or "") >= value
                    for key, value in self._gte_filters.items()
                )
            ]
            if self._order_key:
                rows.sort(
                    key=lambda row: row.get(self._order_key) or "",
                    reverse=self._order_desc,
                )
            if self._range is not None:
                start, end = self._range
                rows = rows[start : end + 1]
            elif self._limit is not None:
                rows = rows[: self._limit]
            return _FakeResponse(rows)

        if self.name == "profiles" and self._op == "select":
            rows = [dict(row) for row in self.client.profiles.values()]
            rows = [
                row for row in rows
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items())
            ]
            rows = [
                row for row in rows
                if all((row.get(key) or "") >= value for key, value in self._gte_filters.items())
            ]
            for field in self._not_null_fields:
                rows = [row for row in rows if row.get(field) is not None]
            if self._limit is not None:
                rows = rows[: self._limit]
            if len(rows) == 1:
                return _FakeResponse(rows[0])
            return _FakeResponse(rows)

        if self.name == "security_events" and self._op == "insert":
            row = dict(self._payload)
            self.client.security_events.append(row)
            return _FakeResponse(row)

        if self.name == "mcp_tokens" and self._op == "select":
            rows = [dict(row) for row in self.client.mcp_tokens]
            rows = [
                row for row in rows
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items())
            ]
            if self._order_key:
                rows.sort(key=lambda row: row.get(self._order_key) or "", reverse=self._order_desc)
            return _FakeResponse(rows[: self._limit] if self._limit is not None else rows)

        if self.name == "mcp_tokens" and self._op == "insert":
            row = {"id": f"mcp-token-{len(self.client.mcp_tokens) + 1}", "status": "active", "created_at": "2026-05-23T21:30:00+00:00", **dict(self._payload)}
            self.client.mcp_tokens.append(row)
            return _FakeResponse([dict(row)])

        if self.name == "mcp_tokens" and self._op == "update":
            updated_rows = []
            for idx, row in enumerate(self.client.mcp_tokens):
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items()):
                    updated = dict(row)
                    updated.update(self._payload)
                    self.client.mcp_tokens[idx] = updated
                    updated_rows.append(dict(updated))
            return _FakeResponse(updated_rows)

        if self.name == "api_keys" and self._op == "select":
            rows = [dict(row) for row in self.client.api_keys]
            rows = [
                row for row in rows
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items())
            ]
            if self._order_key:
                rows.sort(key=lambda row: row.get(self._order_key) or "", reverse=self._order_desc)
            return _FakeResponse(rows[: self._limit] if self._limit is not None else rows)

        if self.name == "api_keys" and self._op == "insert":
            row = {"id": f"api-key-{len(self.client.api_keys) + 1}", "status": "active", "created_at": "2026-06-07T16:50:00+00:00", **dict(self._payload)}
            self.client.api_keys.append(row)
            return _FakeResponse([dict(row)])

        if self.name == "api_keys" and self._op == "update":
            updated_rows = []
            for idx, row in enumerate(self.client.api_keys):
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items()):
                    updated = dict(row)
                    updated.update(self._payload)
                    self.client.api_keys[idx] = updated
                    updated_rows.append(dict(updated))
            return _FakeResponse(updated_rows)

        if self.name == "api_audit_events" and self._op == "select":
            rows = [dict(row) for row in self.client.api_audit_events]
            rows = [
                row for row in rows
                if all((row.get(key) in value) if isinstance(value, set) else (row.get(key) == value) for key, value in self._filters.items())
            ]
            rows = [
                row for row in rows
                if all(row.get(key) != value for key, value in self._neq_filters.items())
            ]
            if self._or_filter == "error_code.is.null,error_code.neq.rate_limited":
                rows = [
                    row for row in rows
                    if row.get("error_code") is None or row.get("error_code") != "rate_limited"
                ]
            rows = [
                row for row in rows
                if all((row.get(key) or "") >= value for key, value in self._gte_filters.items())
            ]
            if self._limit is not None:
                rows = rows[: self._limit]
            return _FakeResponse(rows)

        if self.name == "api_audit_events" and self._op == "insert":
            row = {"id": f"api-audit-{len(self.client.api_audit_events) + 1}", **dict(self._payload)}
            self.client.api_audit_events.append(row)
            return _FakeResponse([dict(row)])

        raise AssertionError(f"Unsupported fake query: table={self.name} op={self._op}")


class _FakeNegatedFilter:
    def __init__(self, table):
        self.table = table

    def is_(self, key, value):
        if value == "null":
            self.table._not_null_fields.add(key)
            return self.table
        raise AssertionError(f"Unsupported fake negated filter: {key} IS NOT {value}")


class _FakeSupabaseClient:
    def __init__(
        self,
        tests,
        runs=None,
        profiles=None,
        mcp_tokens=None,
        api_keys=None,
        api_audit_events=None,
        visibility_probes=None,
    ):
        self.tests = {row["id"]: dict(row) for row in tests}
        self.run_inserts = []
        self.runs = [dict(row) for row in (runs or [])]
        default_profiles = [
            {"id": row.get("user_id"), "email": None, "suspended_at": None, "suspended_reason": None}
            for row in tests
            if row.get("user_id")
        ]
        self.profiles = {row["id"]: dict(row) for row in (profiles or default_profiles) if row.get("id")}
        self.security_events = []
        self.mcp_tokens = [dict(row) for row in (mcp_tokens or [])]
        self.api_keys = [dict(row) for row in (api_keys or [])]
        self.api_audit_events = [dict(row) for row in (api_audit_events or [])]
        self.visibility_probes = [dict(row) for row in (visibility_probes or [])]
        self.rpc_calls = []

    def table(self, name):
        return _FakeTable(self, name)

    def rpc(self, name, params):
        self.rpc_calls.append((name, params))
        if name == "refresh_saved_test_summary":
            self.tests[params["p_test_id"]]["status"] = "running"
            return SimpleNamespace(execute=lambda: _FakeResponse(None))
        if name == "complete_scheduled_test_claim":
            return SimpleNamespace(execute=lambda: _FakeResponse({"already_completed": False}))
        raise AssertionError(f"Unsupported test RPC: {name}")


class _VisibilityFakeResponse:
    def __init__(self, data=None):
        self.data = data


class _VisibilityFakeRpc:
    def __init__(self, client, fn_name, params):
        self.client = client
        self.fn_name = fn_name
        self.params = params

    def execute(self):
        self.client.rpc_calls.append((self.fn_name, self.params))

        if self.fn_name == "start_scheduled_test_claim":
            assert self.params["p_claim_token"], "Execution requires an owned schedule claim"
            response = _VisibilityFakeRpc(self.client, "reserve_one_off_action_credits", {
                "p_action_decision": self.params["p_action_decision"],
                "p_usage_event": self.params["p_usage_event"],
            }).execute()
            return _VisibilityFakeResponse({**response.data, "started": True})
        if self.fn_name == "complete_scheduled_test_claim":
            assert self.params["p_claim_token"]
            return _VisibilityFakeResponse({"already_completed": False})
        if self.fn_name == "claim_saved_content_run":
            row = next((r for r in self.client.tables["runs"] if r["status"] == "queued"
                        and r.get("ca_result", {}).get("mcp", {}).get("action") == "content_intelligence.runs.create"), None)
            if row:
                row["status"] = "running"
                row["ca_result"]["mcp"].update({"worker_id": self.params["p_worker_id"],
                    "started_at": datetime.now(timezone.utc).isoformat()})
            return _VisibilityFakeResponse(row)

        if self.fn_name == "complete_owned_content_run":
            table = self.params["p_table"]
            payload = self.params["p_payload"]
            query = self.client.table(table).update(payload).eq("id", self.params["p_run_id"]).eq("status", "running")
            if table == "content_runs":
                query.eq("worker_id", self.params["p_worker_id"])
            else:
                query.contains("ca_result", {"mcp": {"worker_id": self.params["p_worker_id"]}})
            rows = query.execute().data
            if not rows:
                return _VisibilityFakeResponse(False)
            row = rows[0]
            billing = row.get("metadata") if table == "content_runs" else row["ca_result"]["mcp"].get("billing", {})
            if (billing or {}).get("credits_enforced"):
                _VisibilityFakeRpc(self.client, "record_credit_settlement", {
                    "p_resource_type": "content_run" if table == "content_runs" else "one_off_action",
                    "p_resource_id": row["id"] if table == "content_runs" else billing["action_decision_id"],
                    "p_settled_credits": billing["settlement_target_credits"],
                    "p_terminal_status": "completed" if billing["settlement_target_credits"] > 0 else "released",
                    "p_metadata": {},
                }).execute()
            return _VisibilityFakeResponse(True)
        if self.fn_name == "record_credit_settlement":
            jobs = self.client.tables.setdefault("credit_settlement_jobs", [])
            key = (self.params["p_resource_type"], self.params["p_resource_id"])
            old = next((j for j in jobs if (j["p_resource_type"], j["p_resource_id"]) == key), None)
            if old and old["p_settled_credits"] != self.params["p_settled_credits"]:
                raise ValueError("conflicting settlement outcome")
            if not old:
                jobs.append(dict(self.params))
            return _VisibilityFakeResponse({"status": "pending"})
        if self.fn_name == "apply_credit_settlement":
            job = next(j for j in self.client.tables["credit_settlement_jobs"]
                       if all(j[k] == v for k, v in self.params.items()))
            if "result" in job:
                return _VisibilityFakeResponse(job["result"])
            content = job["p_resource_type"] == "content_run"
            result = _VisibilityFakeRpc(self.client,
                "settle_content_run_credits" if content else "settle_one_off_action_credits", {
                    "p_run_id" if content else "p_action_decision_id": job["p_resource_id"],
                    "p_terminal_status": job["p_terminal_status"],
                    "p_settled_credits": job["p_settled_credits"], "p_metadata": job["p_metadata"],
                }).execute()
            if result.data["status"] not in {"settled", "released"}:
                raise ValueError("invalid settlement result")
            job["result"] = result.data
            if content:
                row = next(r for r in self.client.tables["content_runs"] if r["id"] == job["p_resource_id"])
                row["metadata"].update({"billing_status": result.data["status"],
                    "settled_credits": result.data["settled_credits"], "released_credits": result.data["released_credits"]})
            else:
                for row in self.client.tables["runs"]:
                    billing = ((row.get("ca_result") or {}).get("mcp") or {}).get("billing") or {}
                    if billing.get("action_decision_id") == job["p_resource_id"] and row.get("status") not in {"running", "queued"}:
                        billing.update({"status": result.data["status"], "settled_credits": result.data["settled_credits"],
                            "released_credits": result.data["released_credits"]})
            return result
        if self.fn_name == "reconcile_credit_settlements":
            return _VisibilityFakeResponse({"completed_count": 0, "pending_count": 0})
        if self.fn_name == "get_usage_credit_summary":
            rows = [row for row in self.client.tables["usage_events"] if row.get("user_id") == self.params["p_user_id"]]
            return _VisibilityFakeResponse({
                "used_credit_units": str(sum((engine_service._settled_usage_credit_units(row) for row in rows), Decimal("0"))),
                "since": self.params["p_since"], "timezone": "UTC", "daily_usage": [],
            })
        if self.fn_name == "expire_exhausted_visibility_probes":
            return _VisibilityFakeResponse({"expired_count": 0, "terminal_run_ids": []})
        if self.fn_name == "claim_visibility_probes":
            return self._claim_visibility_probes()
        if self.fn_name == "complete_visibility_probe":
            return self._complete_visibility_probe()
        if self.fn_name == "create_content_run_queue":
            return self._create_content_run_queue()
        if self.fn_name == "settle_content_run_credits":
            return self._settle_content_run_credits()
        if self.fn_name == "reserve_one_off_action_credits":
            return self._reserve_one_off_action_credits()
        if self.fn_name == "settle_one_off_action_credits":
            return self._settle_one_off_action_credits()
        if self.fn_name == "claim_content_runs":
            return self._claim_content_runs()
        if self.fn_name != "create_visibility_run_queue":
            raise AssertionError(f"Unsupported visibility fake RPC: {self.fn_name}")

        action = dict(self.params["p_action_decision"])
        run = dict(self.params["p_visibility_run"])
        probes = [dict(row) for row in self.params["p_visibility_probes"]]
        usage = dict(self.params["p_usage_event"])
        required_credits = Decimal(str(usage["credit_units"]))
        queued_probe_count = sum(1 for row in probes if row.get("status", "queued") == "queued")
        cancelled_probe_count = sum(1 for row in probes if row.get("status") == "cancelled")
        probe_reserved_total = sum(Decimal(str(row.get("reserved_credits") or "0")) for row in probes)
        if queued_probe_count <= 0:
            raise AssertionError("fake visibility queue requires at least one queued probe")
        if queued_probe_count + cancelled_probe_count != len(probes):
            raise AssertionError("fake visibility probes must be queued or cancelled")
        if probe_reserved_total != required_credits:
            raise AssertionError("fake visibility probe reservations must match usage credits")
        remaining_to_reserve = required_credits
        reserved_breakdown = []
        for grant in self.client.tables["credit_grants"]:
            if grant.get("user_id") != run["user_id"]:
                continue
            remaining = Decimal(str(grant.get("remaining_credit_units") or "0"))
            if remaining <= 0:
                continue
            take = min(remaining, remaining_to_reserve)
            grant["remaining_credit_units"] = str(remaining - take)
            reserved_breakdown.append({
                "grant_id": grant.get("id"),
                "credit_units": str(take),
            })
            remaining_to_reserve -= take
            if remaining_to_reserve <= 0:
                break
        if remaining_to_reserve > 0:
            raise AssertionError("insufficient fake credits")
        ledger_id = "credit-ledger-1"
        action["reserved_credit_ledger_id"] = ledger_id
        run["reserved_credits"] = float(required_credits)
        run["queued_probe_count"] = queued_probe_count
        run["cancelled_probe_count"] = cancelled_probe_count
        for probe in probes:
            probe.setdefault("reserved_credits", 0.0)
            probe.setdefault("settled_credits", 0.0)
        self.client.tables["action_decisions"].append(action)
        self.client.tables["visibility_runs"].append(run)
        self.client.tables["visibility_probes"].extend(probes)
        self.client.tables["usage_events"].append(usage)
        self.client.tables["credit_ledger"].append({
            "id": ledger_id,
            "user_id": run["user_id"],
            "action_decision_id": action["id"],
            "usage_event_id": usage["id"],
            "run_id": run["id"],
            "entry_type": "reservation",
            "credit_units": -float(required_credits),
            "status": "pending",
            "metadata": {"grants": reserved_breakdown},
        })
        return _VisibilityFakeResponse(
            {
                "action_decision_id": action["id"],
                "run_id": run["id"],
                "probe_count": len(probes),
                "queued_probe_count": queued_probe_count,
                "skipped_probe_count": cancelled_probe_count,
                "reserved_credit_ledger_id": ledger_id,
                "reserved_credits": float(required_credits),
            }
        )

    def _claim_visibility_probes(self):
        limit = int(self.params.get("p_limit") or 20)
        platform = self.params.get("p_platform")
        worker_id = self.params.get("p_worker_id") or "visibility-worker"
        claimed = []
        for probe in self.client.tables["visibility_probes"]:
            if len(claimed) >= limit:
                break
            if probe.get("status") != "queued":
                continue
            if platform and probe.get("platform") != platform:
                continue
            run = next(
                row
                for row in self.client.tables["visibility_runs"]
                if row.get("id") == probe["run_id"]
            )
            if run.get("status") not in {"queued", "running"}:
                continue
            probe["status"] = "running"
            probe["worker_id"] = worker_id
            probe["lease_expires_at"] = "future"
            probe["attempt_count"] = int(probe.get("attempt_count") or 0) + 1
            run_probes = [
                row
                for row in self.client.tables["visibility_probes"]
                if row.get("run_id") == run["id"]
            ]
            run["status"] = "running"
            run["queued_probe_count"] = sum(
                1 for row in run_probes if row.get("status") == "queued"
            )
            run["running_probe_count"] = sum(
                1 for row in run_probes if row.get("status") == "running"
            )
            payload = dict(probe)
            payload["competitors"] = list(run.get("competitors") or [])
            claimed.append(payload)
        return _VisibilityFakeResponse(
            {
                "claimed_count": len(claimed),
                "worker_id": worker_id,
                "probes": claimed,
            }
        )

    def _complete_visibility_probe(self):
        probe_id = self.params["p_probe_id"]
        worker_id = self.params["p_worker_id"]
        status = self.params["p_status"]
        result = dict(self.params["p_result"])
        probes = self.client.tables["visibility_probes"]
        try:
            probe = next(row for row in probes if row.get("id") == probe_id)
        except StopIteration:
            raise AssertionError(f"fake probe not found: {probe_id}")
        if probe.get("status") != "running":
            raise AssertionError("fake probe must be running before completion")
        if worker_id and probe.get("worker_id") != worker_id:
            raise AssertionError("fake probe lease is owned by another worker")

        settled_credits = self.params.get("p_settled_credits")
        if settled_credits is None:
            settled_credits = probe.get("reserved_credits", 0)
        probe.update(
            {
                "status": status,
                "completed_at": "now",
                "lease_expires_at": None,
                "settled_credits": settled_credits,
                "error_code": result.get("error_code"),
                "error_message": result.get("error_message"),
            }
        )

        result_row = {
            "user_id": probe["user_id"],
            "run_id": probe["run_id"],
            "probe_id": probe["id"],
            "platform": result.get("platform") or probe["platform"],
            "model": result.get("model") or probe.get("model"),
            "prompt": result.get("prompt") or probe["prompt"],
            "response_text": result.get("response_text"),
            "response_excerpt": result.get("response_excerpt"),
            "citations": result.get("citations") or [],
            "body_mentions": result.get("body_mentions") or {},
            "citation_mentions": result.get("citation_mentions") or {},
            "competitor_mentions": result.get("competitor_mentions") or {},
            "mentioned": bool(result.get("mentioned")),
            "tokens_used": int(result.get("tokens_used") or 0),
            "latency_ms": result.get("latency_ms"),
            "error_code": result.get("error_code"),
            "error_message": result.get("error_message"),
            "provider_metadata": result.get("provider_metadata") or {},
        }
        existing_result = next(
            (
                row
                for row in self.client.tables["visibility_probe_results"]
                if row.get("probe_id") == probe["id"]
            ),
            None,
        )
        if existing_result is None:
            self.client.tables["visibility_probe_results"].append(result_row)
        else:
            existing_result.update(result_row)

        run_probes = [
            row
            for row in self.client.tables["visibility_probes"]
            if row.get("run_id") == probe["run_id"]
        ]
        queued = sum(1 for row in run_probes if row.get("status") == "queued")
        running = sum(1 for row in run_probes if row.get("status") == "running")
        succeeded = sum(1 for row in run_probes if row.get("status") == "succeeded")
        errored = sum(1 for row in run_probes if row.get("status") in {"errored", "timed_out"})
        cancelled = sum(1 for row in run_probes if row.get("status") == "cancelled")
        active = queued + running
        if active:
            run_status = "running"
        elif succeeded == len(run_probes):
            run_status = "completed"
        elif succeeded:
            run_status = "partially_completed"
        elif cancelled == len(run_probes):
            run_status = "cancelled"
        else:
            run_status = "failed"
        run = next(
            row
            for row in self.client.tables["visibility_runs"]
            if row.get("id") == probe["run_id"]
        )
        run.update(
            {
                "status": run_status,
                "queued_probe_count": queued,
                "running_probe_count": running,
                "succeeded_probe_count": succeeded,
                "errored_probe_count": errored,
                "cancelled_probe_count": cancelled,
                "settled_credits": sum(
                    float(row.get("settled_credits") or 0) for row in run_probes
                ),
            }
        )
        if not active:
            run_settled_credits = Decimal(str(run.get("settled_credits") or "0"))
            for row in self.client.tables["credit_ledger"]:
                if row.get("run_id") != run["id"]:
                    continue
                reserved_credits = abs(Decimal(str(row.get("credit_units") or "0")))
                release_credits = reserved_credits - run_settled_credits
                release_remaining = release_credits
                for item in (row.get("metadata") or {}).get("grants", []):
                    if release_remaining <= 0:
                        break
                    grant_id = item.get("grant_id")
                    item_credits = Decimal(str(item.get("credit_units") or "0"))
                    release_take = min(item_credits, release_remaining)
                    if grant_id and release_take > 0:
                        grant = next(
                            (
                                grant_row
                                for grant_row in self.client.tables["credit_grants"]
                                if grant_row.get("id") == grant_id
                            ),
                            None,
                        )
                        if grant is None:
                            raise AssertionError("fake reserved grant not found")
                        grant["remaining_credit_units"] = str(
                            (
                                Decimal(str(grant.get("remaining_credit_units") or "0"))
                                + release_take
                            ).quantize(Decimal("0.01"))
                        )
                        release_remaining -= release_take
                if release_remaining > 0:
                    raise AssertionError("fake could not release all visibility credits")
                row["status"] = "settled" if run_settled_credits > 0 else "released"
                row["metadata"] = {
                    **(row.get("metadata") or {}),
                    "reserved_credits": float(reserved_credits),
                    "settled_credits": float(run_settled_credits),
                    "released_credits": float(release_credits),
                }
            for row in self.client.tables["usage_events"]:
                if row.get("run_id") == run["id"]:
                    row["status"] = "settled" if run_settled_credits > 0 else "released"
                    row["metadata"] = {
                        **(row.get("metadata") or {}),
                        "settled_credits": float(run_settled_credits),
                        "released_credits": float(
                            max(Decimal("0.00"), reserved_credits - run_settled_credits)
                        ) if "reserved_credits" in locals() else 0.0,
                    }

        return _VisibilityFakeResponse(
            {
                "probe_id": probe["id"],
                "run_id": probe["run_id"],
                "status": status,
                "run_status": run_status,
                "settled_credits": settled_credits,
                "run_settled_credits": run["settled_credits"],
                "remaining_probe_count": active,
            }
        )

    def _create_content_run_queue(self):
        action = dict(self.params["p_action_decision"])
        run = dict(self.params["p_content_run"])
        usage = dict(self.params["p_usage_event"])
        credits_enforced = bool((run.get("metadata") or {}).get("credits_enforced"))
        required_credits = Decimal(str(usage.get("credit_units") or "0"))
        if action.get("resource_id") != run.get("id"):
            raise AssertionError("fake content action resource_id must match run id")
        if usage.get("resource_id") != run.get("id"):
            raise AssertionError("fake content usage resource_id must match run id")
        if usage.get("action_decision_id") != action.get("id"):
            raise AssertionError("fake content usage action_decision_id must match action id")
        if credits_enforced:
            if usage.get("event_type") != "reservation" or usage.get("status") != "reserved":
                raise AssertionError("fake enforced content usage must be a reserved reservation")
            remaining_to_reserve = required_credits
            reserved_breakdown = []
            for grant in self.client.tables["credit_grants"]:
                if grant.get("user_id") != run["user_id"]:
                    continue
                remaining = Decimal(str(grant.get("remaining_credit_units") or "0"))
                if remaining <= 0:
                    continue
                take = min(remaining, remaining_to_reserve)
                grant["remaining_credit_units"] = str(remaining - take)
                reserved_breakdown.append({
                    "grant_id": grant.get("id"),
                    "credit_units": str(take),
                })
                remaining_to_reserve -= take
                if remaining_to_reserve <= 0:
                    break
            if remaining_to_reserve > 0:
                raise AssertionError("insufficient fake content credits")
            ledger_id = "content-credit-ledger-1"
            action["reserved_credit_ledger_id"] = ledger_id
            run["reserved_credits"] = float(required_credits)
            self.client.tables["credit_ledger"].append({
                "id": ledger_id,
                "user_id": run["user_id"],
                "action_decision_id": action["id"],
                "usage_event_id": usage["id"],
                "run_id": None,
                "entry_type": "reservation",
                "credit_units": -float(required_credits),
                "status": "pending",
                "metadata": {
                    "resource_type": "content_run",
                    "resource_id": run["id"],
                    "grants": reserved_breakdown,
                },
            })
        self.client.tables["action_decisions"].append(action)
        self.client.tables["content_runs"].append(run)
        self.client.tables["usage_events"].append(usage)
        return _VisibilityFakeResponse(
            {
                "action_decision_id": action["id"],
                "run_id": run["id"],
                "estimated_credits": run.get("estimated_credits"),
                "reserved_credits": float(required_credits) if credits_enforced else 0.0,
            }
        )

    def _settle_content_run_credits(self):
        run_id = self.params["p_run_id"]
        terminal_status = self.params["p_terminal_status"]
        settled_credits = Decimal(str(self.params.get("p_settled_credits") or "0"))
        run = next(row for row in self.client.tables["content_runs"] if row.get("id") == run_id)
        usage = next(
            row
            for row in self.client.tables["usage_events"]
            if row.get("resource_type") == "content_run" and row.get("resource_id") == run_id
        )
        ledger = next(
            (
                row
                for row in self.client.tables["credit_ledger"]
                if row.get("action_decision_id") == run.get("action_decision_id")
                and row.get("usage_event_id") == usage.get("id")
            ),
            None,
        )
        if ledger is None:
            usage["status"] = (
                "settled" if terminal_status == "completed"
                else "released" if terminal_status == "released"
                else "failed"
            )
            return _VisibilityFakeResponse({"status": "no_credit_reservation"})
        reserved_credits = abs(Decimal(str(ledger.get("credit_units") or "0")))
        release_credits = reserved_credits - settled_credits
        if release_credits < 0:
            raise AssertionError("fake content settled credits exceed reservation")
        remaining_release = release_credits
        for grant_reservation in (ledger.get("metadata") or {}).get("grants", []):
            if remaining_release <= 0:
                break
            grant_id = grant_reservation.get("grant_id")
            grant = next((row for row in self.client.tables["credit_grants"] if row.get("id") == grant_id), None)
            if grant is None:
                continue
            reserved_from_grant = Decimal(str(grant_reservation.get("credit_units") or "0"))
            take = min(reserved_from_grant, remaining_release)
            grant["remaining_credit_units"] = str(Decimal(str(grant.get("remaining_credit_units") or "0")) + take)
            remaining_release -= take
        if remaining_release > 0:
            raise AssertionError("fake content could not release all credits")
        ledger["status"] = "settled" if settled_credits > 0 else "released"
        usage["status"] = (
            "settled" if terminal_status == "completed"
            else "released" if terminal_status == "released"
            else "failed"
        )
        run["settled_credits"] = float(settled_credits)
        return _VisibilityFakeResponse({
            "status": ledger["status"],
            "reserved_credits": float(reserved_credits),
            "settled_credits": float(settled_credits),
            "released_credits": float(release_credits),
        })

    def _reserve_one_off_action_credits(self):
        action = dict(self.params["p_action_decision"])
        usage = dict(self.params["p_usage_event"])
        required_credits = Decimal(str(usage.get("credit_units") or "0"))
        action_id = action.get("id")
        if action.get("resource_type") != "one_off_action":
            raise AssertionError("fake one-off action resource_type must be one_off_action")
        if action.get("resource_id") != action_id:
            raise AssertionError("fake one-off action resource_id must match action id")
        if usage.get("resource_type") != "one_off_action":
            raise AssertionError("fake one-off usage resource_type must be one_off_action")
        if usage.get("resource_id") != action_id:
            raise AssertionError("fake one-off usage resource_id must match action id")
        if usage.get("event_type") != "reservation" or usage.get("status") != "reserved":
            raise AssertionError("fake one-off usage must be a reserved reservation")
        remaining_to_reserve = required_credits
        reserved_breakdown = []
        for grant in self.client.tables["credit_grants"]:
            if grant.get("user_id") != action["user_id"]:
                continue
            remaining = Decimal(str(grant.get("remaining_credit_units") or "0"))
            if remaining <= 0:
                continue
            take = min(remaining, remaining_to_reserve)
            grant["remaining_credit_units"] = str(remaining - take)
            reserved_breakdown.append({
                "grant_id": grant.get("id"),
                "credit_units": str(take),
            })
            remaining_to_reserve -= take
            if remaining_to_reserve <= 0:
                break
        if remaining_to_reserve > 0:
            raise AssertionError("insufficient fake one-off credits")
        ledger_id = "one-off-credit-ledger-1"
        action["reserved_credit_ledger_id"] = ledger_id
        self.client.tables["action_decisions"].append(action)
        self.client.tables["usage_events"].append(usage)
        self.client.tables["credit_ledger"].append({
            "id": ledger_id,
            "user_id": action["user_id"],
            "action_decision_id": action_id,
            "usage_event_id": usage["id"],
            "run_id": None,
            "action_name": action["action_name"],
            "entry_type": "reservation",
            "credit_units": -float(required_credits),
            "status": "pending",
            "metadata": {
                "resource_type": "one_off_action",
                "resource_id": action_id,
                "grants": reserved_breakdown,
            },
        })
        return _VisibilityFakeResponse({
            "action_decision_id": action_id,
            "usage_event_id": usage["id"],
            "reserved_credit_ledger_id": ledger_id,
            "reserved_credits": float(required_credits),
        })

    def _settle_one_off_action_credits(self):
        action_id = self.params["p_action_decision_id"]
        terminal_status = self.params["p_terminal_status"]
        settled_credits = Decimal(str(self.params.get("p_settled_credits") or "0"))
        usage = next(
            row
            for row in self.client.tables["usage_events"]
            if row.get("resource_type") == "one_off_action"
            and row.get("resource_id") == action_id
        )
        ledger = next(
            row
            for row in self.client.tables["credit_ledger"]
            if row.get("action_decision_id") == action_id
            and row.get("usage_event_id") == usage.get("id")
        )
        if ledger.get("status") != "pending":
            return _VisibilityFakeResponse({
                "status": "already_final",
                "ledger_status": ledger.get("status"),
            })
        reserved_credits = abs(Decimal(str(ledger.get("credit_units") or "0")))
        release_credits = reserved_credits - settled_credits
        if release_credits < 0:
            raise AssertionError("fake one-off settled credits exceed reservation")
        remaining_release = release_credits
        for grant_reservation in (ledger.get("metadata") or {}).get("grants", []):
            if remaining_release <= 0:
                break
            grant_id = grant_reservation.get("grant_id")
            grant = next((row for row in self.client.tables["credit_grants"] if row.get("id") == grant_id), None)
            if grant is None:
                continue
            reserved_from_grant = Decimal(str(grant_reservation.get("credit_units") or "0"))
            take = min(reserved_from_grant, remaining_release)
            grant["remaining_credit_units"] = str(Decimal(str(grant.get("remaining_credit_units") or "0")) + take)
            remaining_release -= take
        if remaining_release > 0:
            raise AssertionError("fake one-off could not release all credits")
        ledger["status"] = "settled" if settled_credits > 0 else "released"
        usage["status"] = "settled" if terminal_status == "completed" else "released"
        return _VisibilityFakeResponse({
            "status": ledger["status"],
            "reserved_credits": float(reserved_credits),
            "settled_credits": float(settled_credits),
            "released_credits": float(release_credits),
        })

    def _claim_content_runs(self):
        limit = int(self.params.get("p_limit") or 5)
        worker_id = self.params.get("p_worker_id") or "content-worker"
        claimed = []
        for run in self.client.tables["content_runs"]:
            if len(claimed) >= limit:
                break
            if run.get("status") != "queued":
                continue
            run["status"] = "running"
            run["started_at"] = run.get("started_at") or "now"
            run["worker_id"] = worker_id
            run["lease_expires_at"] = "future"
            metadata = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
            metadata = dict(metadata or {})
            metadata["lease"] = {"worker_id": worker_id}
            run["metadata"] = metadata
            claimed.append(dict(run))
        return _VisibilityFakeResponse(
            {
                "claimed_count": len(claimed),
                "worker_id": worker_id,
                "runs": claimed,
            }
        )


class _VisibilityFakeTable:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        self._op = None
        self._payload = None
        self._filters = {}
        self._contains_filters = {}
        self._in_filters = {}
        self._lt_filters = {}
        self._limit = None
        self._single = False
        self._order = None

    def select(self, _fields):
        self._op = "select"
        return self

    def eq(self, key, value):
        if key == "ca_result" and isinstance(value, str):
            value = json.loads(value)
        self._filters[key] = value
        return self

    def contains(self, key, value):
        self._contains_filters[key] = value
        return self

    def _matches_contains(self, row):
        def contains(actual, expected):
            return isinstance(actual, dict) and all(
                contains(actual.get(k), v) if isinstance(v, dict) else actual.get(k) == v
                for k, v in expected.items())
        return all(contains(row.get(k), v) for k, v in self._contains_filters.items())

    def in_(self, key, values):
        self._in_filters[key] = set(values)
        return self

    def lt(self, key, value):
        self._lt_filters[key] = value
        return self

    def limit(self, value):
        self._limit = value
        return self

    def order(self, key, desc=False):
        self._order = (key, bool(desc))
        return self

    def single(self):
        self._single = True
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def execute(self):
        rows = self.client.tables.setdefault(self.name, [])
        if self._op == "select":
            selected = [
                dict(row)
                for row in rows
                if all(row.get(key) == value for key, value in self._filters.items())
                and all(row.get(key) in values for key, values in self._in_filters.items())
                and all(str(row.get(key) or "") < str(value) for key, value in self._lt_filters.items())
                and self._matches_contains(row)
            ]
            if self._order:
                key, desc = self._order
                selected.sort(key=lambda row: row.get(key) or "", reverse=desc)
            if self._limit is not None:
                selected = selected[: self._limit]
            if self._single:
                return _VisibilityFakeResponse(selected[0] if selected else None)
            return _VisibilityFakeResponse(selected)

        if self._op == "insert":
            payloads = (
                self._payload
                if isinstance(self._payload, list)
                else [self._payload]
            )
            inserted = []
            for payload in payloads:
                row = dict(payload)
                rows.append(row)
                inserted.append(row)
            return _VisibilityFakeResponse(inserted)

        if self._op == "update":
            updated = []
            for idx, row in enumerate(rows):
                if all(row.get(key) == value for key, value in self._filters.items()) and self._matches_contains(row):
                    new_row = dict(row)
                    new_row.update(self._payload)
                    rows[idx] = new_row
                    updated.append(new_row)
            return _VisibilityFakeResponse(updated)

        raise AssertionError(
            f"Unsupported visibility fake query: {self.name} {self._op}"
        )


class _VisibilityFakeClient:
    def __init__(
        self,
        *,
        profiles=None,
        tests=None,
        runs=None,
        credit_grants=None,
        credit_ledger=None,
        usage_events=None,
        visibility_runs=None,
        visibility_probes=None,
        visibility_probe_results=None,
        content_runs=None,
    ):
        self.tables = {
            "profiles": [
                dict(row)
                for row in (
                    profiles
                    or [
                        {
                            "id": "user-1",
                            "email": "user@example.com",
                            "suspended_at": None,
                            "suspended_reason": None,
                        }
                    ]
                )
            ],
            "tests": [dict(row) for row in (tests or [])],
            "runs": [dict(row) for row in (runs or [])],
            "credit_grants": [dict(row) for row in (credit_grants or [])],
            "visibility_runs": [dict(row) for row in (visibility_runs or [])],
            "action_decisions": [],
            "visibility_probes": [dict(row) for row in (visibility_probes or [])],
            "visibility_probe_results": [
                dict(row) for row in (visibility_probe_results or [])
            ],
            "content_runs": [dict(row) for row in (content_runs or [])],
            "usage_events": [dict(row) for row in (usage_events or [])],
            "credit_ledger": [dict(row) for row in (credit_ledger or [])],
            "security_events": [],
        }
        self.rpc_calls = []

    def table(self, name):
        return _VisibilityFakeTable(self, name)

    def rpc(self, fn_name, params):
        return _VisibilityFakeRpc(self, fn_name, params)


def test_engine_api_docs_disabled_by_default():
    client = TestClient(engine_service.app)

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404






def test_direct_run_and_retired_routes_are_gone(monkeypatch):
    """The debug direct-run route and retired Technical Monitoring routes no longer exist."""

    called = []
    monkeypatch.setattr(engine_service, "_execute_ci_run", lambda **kwargs: called.append(kwargs))

    client = TestClient(engine_service.app)
    ci_resp = client.post("/v1/ci/run", json={"url": "https://example.com"})
    tm_resp = client.post(
        "/v1/runs/sync",
        json={"url": "https://example.com", "rule": "R", "extraction_mode": "ssr"},
    )
    download_resp = client.get("/v1/runs/00000000-0000-4000-8000-000000000001/download")

    assert ci_resp.status_code == 404
    assert tm_resp.status_code == 404
    assert download_resp.status_code == 404
    assert called == []


def test_execute_ci_run_score_depth_skips_prompt_layers(monkeypatch):
    """Score-depth CI should stop after serialization, trends, and scoring."""

    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_build_run_dir", lambda url, test_id=None: "/tmp/ci-run")
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *args, **kwargs: {"ssr": {"http_status": 200, "body_text": {"body_text": "body"}}},
    )
    monkeypatch.setattr(engine_service, "serialize_for_content_analysis", lambda extraction, url: "serialized content view")
    monkeypatch.setattr(
        engine_service,
        "discover_trends",
        lambda content_view, url, language, country: {"industry": "SaaS", "trends": [{"topic": "AI agents"}]},
    )
    monkeypatch.setattr(
        engine_service,
        "score_content",
        lambda content_view, trends, url, prev_scores, language: {
            "overall_score": 72,
            "overall_band": "Good",
            "top_recommendations": ["Add examples."],
        },
    )
    prompt_calls = []
    monkeypatch.setattr(engine_service, "generate_ac_prompts", lambda **kwargs: prompt_calls.append(kwargs))
    monkeypatch.setattr(engine_service, "analyze_prompt_satisfaction", lambda *args, **kwargs: prompt_calls.append(kwargs))

    result = engine_service._execute_ci_run(
        url="example.com",
        test_id="ci-score",
        language="en",
        country="US",
        analysis_depth=engine_service.CI_ANALYSIS_DEPTH_SCORE,
    )

    assert result["status"] == "good"
    ca_result = result["ca_result"]
    assert ca_result["analysis_depth"] == "score"
    assert ca_result["scores"]["overall_score"] == 72
    assert "suggested_prompts" not in ca_result
    assert "prompt_satisfaction" not in ca_result
    assert prompt_calls == []


def test_execute_ci_run_full_depth_runs_prompt_and_recommendation_layers(monkeypatch):
    """Full-depth CI should preserve the manual run behavior."""

    import sleepwalker.ca_recommendations as ca_recommendations

    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_build_run_dir", lambda url, test_id=None: "/tmp/ci-run")
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *args, **kwargs: {"ssr": {"http_status": 200, "body_text": {"body_text": "body"}}},
    )
    monkeypatch.setattr(engine_service, "serialize_for_content_analysis", lambda extraction, url: "serialized content view")
    monkeypatch.setattr(
        engine_service,
        "discover_trends",
        lambda content_view, url, language, country: {"industry": "SaaS", "trends": [{"topic": "AI agents"}]},
    )
    monkeypatch.setattr(
        engine_service,
        "score_content",
        lambda content_view, trends, url, prev_scores, language: {
            "overall_score": 83,
            "overall_band": "Strong",
            "top_recommendations": ["Old recommendation."],
        },
    )
    monkeypatch.setattr(
        engine_service,
        "generate_ac_prompts",
        lambda *args, **kwargs: {"prompts": ["How do teams choose AI agent software?"]},
    )
    monkeypatch.setattr(
        engine_service,
        "analyze_prompt_satisfaction",
        lambda content_view, prompts, url, language: {
            "prompt_analysis": [{"prompt": prompts[0], "gap": "No examples", "action": "Add examples"}],
            "error": None,
        },
    )
    monkeypatch.setattr(
        ca_recommendations,
        "synthesize_recommendation_items",
        lambda scores, prompt_satisfaction, url, language: [
            {"label": "Add Agent Examples", "recommendation": "Add concrete AI agent examples."}
        ],
    )

    result = engine_service._execute_ci_run(
        url="example.com",
        test_id="ci-full",
        language="en",
        country="US",
        analysis_depth=engine_service.CI_ANALYSIS_DEPTH_FULL,
    )

    assert result["status"] == "strong"
    ca_result = result["ca_result"]
    assert ca_result["analysis_depth"] == "full"
    assert ca_result["suggested_prompts"] == ["How do teams choose AI agent software?"]
    assert ca_result["prompt_satisfaction"][0]["action"] == "Add examples"
    assert ca_result["scores"]["top_recommendations"] == ["Add concrete AI agent examples."]
    assert ca_result["scores"]["top_recommendation_labels"] == ["Add Agent Examples"]


def test_ac_generate_prompts_requires_supabase_user_auth(monkeypatch):
    """Prompt generation is expensive and must not run without a user JWT."""

    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)

    called = []
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: called.append(1))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/ac/generate-prompts",
        json={"url": "https://example.com", "brand_name": "Example"},
    )

    assert resp.status_code == 401
    assert called == []


def test_ac_generate_prompts_with_supabase_user_auth(monkeypatch, credits_not_enforced):
    """Authenticated prompt generation keeps the existing extraction/generation flow."""

    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-1", "email": "u@example.com", "role": "authenticated"},
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *a, **kw: {"ssr": {"http_status": 200, "body_text": "Useful page content"}},
    )
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "This is enough content for prompt generation and exceeds the minimum length.",
    )
    monkeypatch.setattr(
        engine_service,
        "generate_ac_prompts",
        lambda **kw: {"prompts": ["Prompt one", "Prompt two"], "model": "fake-model"},
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/ac/generate-prompts",
        headers={"Authorization": "Bearer valid-token"},
        json={"url": "example.com", "brand_name": "Example"},
    )

    assert resp.status_code == 200
    assert resp.json()["prompts"] == ["Prompt one", "Prompt two"]
    assert resp.json()["url"] == "https://example.com"
    assert "billing" not in resp.json()
    assert "payload_limits" not in resp.json()


def test_internal_mcp_suggest_visibility_prompts_returns_compact_billable_payload(monkeypatch, credits_not_enforced):
    """MCP prompt suggestion reuses dashboard logic without returning raw content."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *a, **kw: {"ssr": {"http_status": 200, "body_text": "Useful page content"}},
    )
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "This is enough content for prompt generation and exceeds the minimum length.",
    )
    monkeypatch.setattr(
        engine_service,
        "generate_ac_prompts",
        lambda **kw: {
            "prompts": ["Prompt one", "Prompt two"],
            "model": "fake-model",
            "raw_response": "should not leak",
        },
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/visibility/prompts/suggest",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com",
            "brand_name": "Example",
            "language": "en",
            "country": "US",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["prompt_suggestion"]
    assert payload["url"] == "https://example.com"
    assert payload["brand_name"] == "Example"
    assert payload["prompts"] == ["Prompt one", "Prompt two"]
    assert payload["prompt_count"] == 2
    assert payload["model"] == "fake-model"
    assert payload["billing"] == {
        "billable": True,
        "credit_action": "visibility.prompts.suggest",
        "estimated_credits": "1.00",
        "credits_enforced": False,
        "reason": "prompt_generation_completed",
    }
    assert payload["payload_limits"] == {
        "content_view_returned": False,
        "raw_llm_response_returned": False,
        "max_prompt_count": 5,
    }
    assert "content_view" not in payload
    assert "raw_response" not in payload


def test_internal_mcp_serialize_page_content_returns_bounded_payload(monkeypatch, credits_not_enforced):
    """MCP content serialization returns a chunked content view, not raw extraction."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    captured = {}

    def fake_process_url(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return {"ssr": {"http_status": 200, "body_text": {"body_text": "not used directly"}}}

    monkeypatch.setattr(engine_service, "process_url", fake_process_url)
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "abcdefghijklmnopqrstuvwxyz",
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com",
            "extraction_mode": "ssr",
            "max_chars": 5,
            "offset": 2,
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["serialization"]
    assert payload["url"] == "https://example.com"
    assert payload["extraction_mode"] == "ssr"
    assert payload["engine_mode"] == "ssr_only"
    assert payload["content_view"] == "cdefg"
    assert payload["content_view_offset"] == 2
    assert payload["content_view_chars"] == 26
    assert payload["content_view_truncated"] is True
    assert payload["next_offset"] == 7
    assert payload["billing"] == {
        "billable": True,
        "credit_action": "pages.content.serialize",
        "estimated_credits": "1.00",
        "credits_enforced": False,
        "reason": "content_serialization_completed",
    }
    assert payload["payload_limits"] == {"raw_extraction_returned": False, "max_chars": 5}
    assert "raw_extraction" not in payload
    assert captured["kwargs"]["extraction_mode"] == "ssr_only"
    assert captured["kwargs"]["run_dir"] is None


def test_internal_mcp_serialize_page_content_empty_extraction_is_not_success(monkeypatch, credits_not_enforced):
    """Empty extraction should not be returned as a successful content view."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(engine_service, "process_url", lambda *args, **kwargs: {"ssr": {}})

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 200
    payload = resp.json()["serialization"]
    assert payload["serialization_issue"] is True
    assert payload["issue_kind"] == "empty_extraction"
    assert payload["billing"]["billable"] is False
    assert "content_view" not in payload


def test_internal_mcp_serialize_page_content_settles_one_off_credits_when_enforced(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "10.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *args, **kwargs: {"ssr": {"http_status": 200, "body_text": "Useful page content"}},
    )
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "This is enough serialized content to settle the action.",
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 200
    payload = resp.json()["serialization"]
    assert payload["billing"]["billable"] is True
    assert payload["billing"]["credits_enforced"] is True
    assert payload["billing"]["status"] == "settled"
    assert payload["billing"]["reserved_credits"] == "1.00"
    assert payload["billing"]["settled_credits"] == "1.00"
    assert payload["billing"]["released_credits"] == "0.00"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "9.00"
    assert fake_db.tables["usage_events"][0]["source"] == "mcp"
    assert fake_db.tables["usage_events"][0]["action_name"] == "pages.content.serialize"
    assert fake_db.tables["usage_events"][0]["status"] == "settled"
    assert fake_db.tables["credit_ledger"][0]["status"] == "settled"
    assert fake_db.tables["credit_ledger"][0]["credit_units"] == -1.0


def test_internal_mcp_serialize_page_content_releases_one_off_credits_for_blocked_page(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "10.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *args, **kwargs: {"ssr": {"http_status": 403, "body_text": ""}},
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 200
    payload = resp.json()["serialization"]
    assert payload["blocked"] is True
    assert payload["billing"]["billable"] is False
    assert payload["billing"]["credits_enforced"] is True
    assert payload["billing"]["status"] == "released"
    assert payload["billing"]["settled_credits"] == "0.00"
    assert payload["billing"]["released_credits"] == "1.00"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "10.00"
    assert fake_db.tables["usage_events"][0]["status"] == "released"
    assert fake_db.tables["credit_ledger"][0]["status"] == "released"


def test_internal_mcp_score_content_denies_before_work_when_one_off_credits_are_insufficient(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "1.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "process_url", lambda *args, **kwargs: pytest.fail("work should not start"))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/content/score",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com",
            "trends": [{"topic": "Agent search optimization"}],
        },
    )

    assert resp.status_code == 402
    assert resp.json()["detail"]["error"] == "insufficient_credits"
    assert resp.json()["detail"]["required_credits"] == 2.0
    assert resp.json()["detail"]["available_credits"] == 1.0
    assert fake_db.tables["action_decisions"] == []
    assert fake_db.tables["usage_events"] == []
    assert fake_db.tables["credit_ledger"] == []


def test_internal_mcp_discover_content_trends_returns_compact_billable_payload(monkeypatch, credits_not_enforced):
    """MCP trend discovery returns trends/citations without raw content or raw LLM text."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *a, **kw: {"ssr": {"http_status": 200, "body_text": "Useful page content"}},
    )
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "This is enough serialized content for trend discovery.",
    )
    monkeypatch.setattr(
        engine_service,
        "discover_trends",
        lambda content_view, url, language, country: {
            "industry": "AI visibility software",
            "trends": [
                {
                    "topic": "Agent search optimization",
                    "description": "AI agents increasingly choose vendors through cited sources.",
                    "relevance": "high",
                    "opportunity": "Add comparison content for agent search.",
                    "extra_internal_field": "should not leak",
                }
            ],
            "citations": ["https://example.org/report", "https://example.net/article"],
            "model": "sonar-test",
            "tokens_used": 321,
            "elapsed_seconds": 1.25,
            "analysis_date": "2026-06-06T00:00:00+00:00",
            "url": "https://example.com",
            "raw_response": "should not leak",
            "error": None,
        },
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/trends/discover",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com",
            "extraction_mode": "ssr",
            "language": "en",
            "country": "US",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["trend_discovery"]
    assert payload["url"] == "https://example.com"
    assert payload["industry"] == "AI visibility software"
    assert payload["trend_count"] == 1
    assert payload["trends"] == [{
        "topic": "Agent search optimization",
        "description": "AI agents increasingly choose vendors through cited sources.",
        "relevance": "high",
        "opportunity": "Add comparison content for agent search.",
    }]
    assert payload["citations"] == ["https://example.org/report", "https://example.net/article"]
    assert payload["billing"] == {
        "billable": True,
        "credit_action": "content_intelligence.trends.discover",
        "estimated_credits": "1.00",
        "credits_enforced": False,
        "reason": "trend_discovery_completed",
    }
    assert payload["payload_limits"] == {
        "content_view_returned": False,
        "raw_extraction_returned": False,
        "raw_llm_response_returned": False,
        "max_trend_count": 5,
        "max_citation_count": 10,
    }
    assert "content_view" not in payload
    assert "raw_response" not in payload
    assert "extra_internal_field" not in payload["trends"][0]


def test_internal_mcp_score_content_with_supplied_trends_returns_compact_payload(monkeypatch, credits_not_enforced):
    """MCP content scoring can reuse supplied trends without returning raw content."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *a, **kw: {"ssr": {"http_status": 200, "body_text": "Useful page content"}},
    )
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "This is enough serialized content for content scoring.",
    )
    monkeypatch.setattr(
        engine_service,
        "discover_trends",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("supplied trends should be reused")),
    )
    monkeypatch.setattr(
        engine_service,
        "score_content",
        lambda content_view, trends_result, url, prev_scores, language: {
            "page_type": "homepage",
            "scope": "Explains Sleepwalker.",
            "sufficiency": {"verdict": "partial", "score": 68, "reasoning": "Clear but light."},
            "freshness": {"score": 72, "reasoning": "Recent enough."},
            "trend_scores": [
                {
                    "topic": trends_result["trends"][0]["topic"],
                    "topic_label": "Agent Search",
                    "canonical_id": "agent-search",
                    "relevance": 91,
                    "coverage": 38,
                    "gap": "Needs more evidence.",
                    "recommendation_label": "Add Evidence",
                    "recommendation": "Add current agent-search evidence.",
                    "internal_note": "should not leak",
                }
            ],
            "overall_score": 69,
            "overall_band": "Average",
            "overall_score_note": None,
            "top_recommendations": ["Add current agent-search evidence."],
            "top_recommendation_labels": ["Add Evidence"],
            "model": "gpt-test",
            "tokens_used": 456,
            "elapsed_seconds": 1.5,
            "analysis_date": "2026-06-06T00:00:00+00:00",
            "url": "https://example.com",
            "raw_response": "should not leak",
            "error": None,
        },
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/content/score",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com",
            "extraction_mode": "ssr",
            "industry": "AI visibility software",
            "trends": [{
                "topic": "Agent search optimization",
                "description": "AI agents increasingly choose vendors through cited sources.",
                "relevance": "high",
                "opportunity": "Add comparison content.",
            }],
            "language": "en",
            "country": "US",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["content_score"]
    assert payload["url"] == "https://example.com"
    assert payload["industry"] == "AI visibility software"
    assert payload["trend_source"] == "provided"
    assert payload["trend_count"] == 1
    assert payload["overall_score"] == 69
    assert payload["overall_band"] == "Average"
    assert payload["trend_scores"] == [{
        "topic": "Agent search optimization",
        "topic_label": "Agent Search",
        "canonical_id": "agent-search",
        "relevance": 91,
        "coverage": 38,
        "gap": "Needs more evidence.",
        "recommendation_label": "Add Evidence",
        "recommendation": "Add current agent-search evidence.",
    }]
    assert payload["billing"] == {
        "billable": True,
        "credit_action": "content_intelligence.content.score",
        "estimated_credits": "2.00",
        "credits_enforced": False,
        "reason": "content_scoring_completed",
    }
    assert payload["payload_limits"] == {
        "content_view_returned": False,
        "raw_extraction_returned": False,
        "raw_llm_response_returned": False,
        "max_trend_count": 5,
        "max_trend_score_count": 5,
        "max_recommendation_count": 3,
    }
    assert "content_view" not in payload
    assert "raw_response" not in payload
    assert "internal_note" not in payload["trend_scores"][0]


def test_internal_mcp_score_content_without_trends_discovers_them(monkeypatch, credits_not_enforced):
    """MCP content scoring can discover trends internally when none are supplied."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *a, **kw: {"ssr": {"http_status": 200, "body_text": "Useful page content"}},
    )
    monkeypatch.setattr(
        engine_service,
        "serialize_for_content_analysis",
        lambda extraction, url: "This is enough serialized content for content scoring.",
    )
    monkeypatch.setattr(
        engine_service,
        "discover_trends",
        lambda content_view, url, language, country: {
            "industry": "AI visibility software",
            "trends": [{"topic": "Agent search optimization", "description": "Agents cite sources"}],
            "citations": [],
            "model": "sonar-test",
            "tokens_used": 111,
            "elapsed_seconds": 0.5,
            "analysis_date": "2026-06-06T00:00:00+00:00",
            "error": None,
        },
    )
    monkeypatch.setattr(
        engine_service,
        "score_content",
        lambda content_view, trends_result, url, prev_scores, language: {
            "page_type": "homepage",
            "scope": "Explains Sleepwalker.",
            "sufficiency": {"verdict": "partial", "score": 68},
            "freshness": {"score": 72},
            "trend_scores": [],
            "overall_score": 70,
            "overall_band": "Good",
            "overall_score_note": None,
            "top_recommendations": [],
            "top_recommendation_labels": [],
            "model": "gpt-test",
            "tokens_used": 222,
            "elapsed_seconds": 0.75,
            "analysis_date": "2026-06-06T00:00:01+00:00",
            "error": None,
        },
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/content/score",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 200
    payload = resp.json()["content_score"]
    assert payload["trend_source"] == "discovered"
    assert payload["industry"] == "AI visibility software"
    assert payload["trend_count"] == 1
    assert payload["overall_score"] == 70
    assert payload["billing"]["estimated_credits"] == "3.00"
    assert payload["billing"]["credits_enforced"] is False


def test_internal_mcp_create_content_run_queues_saved_ci_run(monkeypatch, credits_not_enforced):
    """MCP CI run creation should persist a worker-visible runs row for an owned saved CI test."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _FakeSupabaseClient([
        {
            "id": "ci-1",
            "user_id": "user-1",
            "name": "Homepage CI",
            "url": "example.com",
            "test_type": "content_intelligence",
            "language": "en",
            "country": "US",
        }
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_execute_ci_run", lambda **kwargs: pytest.fail("CI run should not execute synchronously"))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "test_id": "ci-1",
            "analysis_depth": "score",
            "idempotency_key": "idem-1",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["content_run"]
    assert payload["test_id"] == "ci-1"
    assert payload["test_name"] == "Homepage CI"
    assert payload["status"] == "running"
    assert payload["source"] == "mcp"
    assert payload["analysis_depth"] == "score"
    assert payload["overall_score"] is None
    assert payload["overall_band"] is None
    assert payload["result_available"] is False
    assert payload["followup_tool"] == "get_sleepwalker_run_result"
    assert payload["billing"] == {
        "billable": True,
        "credit_action": "content_intelligence.runs.create",
        "estimated_credits": "3.00",
        "credits_enforced": False,
        "reason": "content_run_queued",
    }
    assert payload["payload_limits"]["ca_result_returned"] is False
    assert "ca_result" not in payload

    assert len(fake_db.run_inserts) == 1
    inserted = fake_db.run_inserts[0]
    assert inserted["id"] == payload["run_id"]
    assert inserted["test_id"] == "ci-1"
    assert inserted["user_id"] == "user-1"
    assert inserted["status"] == "running"
    assert inserted["overall_score"] is None
    assert inserted["ca_result"]["mcp"] == {
        "source": "mcp",
        "action": "content_intelligence.runs.create",
        "analysis_depth": "score",
        "token_id": "tok-1",
        "idempotency_key": "idem-1",
        "queued_at": inserted["created_at"],
        "queued_by": "mcp",
    }
    assert fake_db.tests["ci-1"]["status"] == "running"
    assert "last_run" not in fake_db.tests["ci-1"]


def test_internal_mcp_content_run_status_falls_back_to_saved_ci_run(monkeypatch):
    """Saved CI test run IDs should not fail when an agent calls the direct CI status tool."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    fake_db = _VisibilityFakeClient(
        tests=[
            {
                "id": "ci-1",
                "user_id": "user-1",
                "name": "Homepage CI",
                "url": "https://example.com",
                "test_type": "content_intelligence",
                "language": "en",
                "country": "US",
                "status": "running",
            }
        ],
        runs=[
            {
                "id": "00000000-0000-4000-8000-000000000101",
                "test_id": "ci-1",
                "user_id": "user-1",
                "status": "running",
                "explanation": "Content Intelligence run queued.",
                "url": "https://example.com",
                "overall_score": None,
                "overall_band": None,
                "created_at": "2026-06-28T00:00:00+00:00",
                "ca_result": {
                    "mcp": {
                        "source": "mcp",
                        "action": "content_intelligence.runs.create",
                        "analysis_depth": "score",
                        "token_id": "tok-1",
                        "idempotency_key": "idem-1",
                    }
                },
            }
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs/00000000-0000-4000-8000-000000000101/status",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "include_results": False,
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["run_id"] == "00000000-0000-4000-8000-000000000101"
    assert payload["test_id"] == "ci-1"
    assert payload["test_name"] == "Homepage CI"
    assert payload["status"] == "running"
    assert payload["analysis_depth"] == "score"
    assert payload["language"] == "en"
    assert payload["country"] == "US"
    assert payload["estimated_credits"] == "3.00"
    assert payload["settled_credits"] == "0.00"
    assert payload["result_available"] is False
    assert payload["followup_tool"] == "get_sleepwalker_run_result"
    assert payload["payload_limits"]["ca_result_returned"] is False
    engine_service.ContentRunStatusResponse(**payload)


def test_internal_mcp_create_content_run_queues_direct_url_content_run(monkeypatch, credits_not_enforced):
    """MCP CI run creation can persist a standalone direct-URL run without creating a hidden test."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient()
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_execute_ci_run", lambda **kwargs: pytest.fail("CI run should not execute synchronously"))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com/new-page",
            "analysis_depth": "full",
            "language": "et",
            "country": "EE",
            "idempotency_key": "direct-ci-idem-1",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["content_run"]
    assert payload["status"] == "queued"
    assert payload["analysis_depth"] == "full"
    assert payload["estimated_credits"] == "6.00"
    assert len(fake_db.tables["content_runs"]) == 1
    assert fake_db.tables["content_runs"][0]["url"] == "https://example.com/new-page"
    assert fake_db.tables["content_runs"][0]["test_id"] is None
    assert fake_db.tables["content_runs"][0]["source"] == "mcp"
    assert fake_db.tables["content_runs"][0]["created_by_actor_type"] == "mcp_token"
    assert fake_db.tables["content_runs"][0]["language"] == "et"
    assert fake_db.tables["content_runs"][0]["country"] == "EE"
    assert fake_db.tables["action_decisions"][0]["resource_type"] == "content_run"
    assert fake_db.tables["usage_events"][0]["resource_type"] == "content_run"
    assert fake_db.tables["usage_events"][0].get("run_id") is None
    assert fake_db.tables["usage_events"][0]["resource_id"] == fake_db.tables["content_runs"][0]["id"]


def test_list_content_runs_supports_cursor_pagination():
    fake_db = _VisibilityFakeClient(
        content_runs=[
            {
                "id": "content-old",
                "user_id": "user-1",
                "status": "completed",
                "source": "api",
                "created_at": "2026-06-04T10:00:00+00:00",
                "url": "https://old.example.com",
                "analysis_depth": "score",
                "estimated_credits": "3.00",
                "settled_credits": "3.00",
            },
            {
                "id": "content-new",
                "user_id": "user-1",
                "status": "completed",
                "source": "api",
                "created_at": "2026-06-05T10:00:00+00:00",
                "url": "https://new.example.com",
                "analysis_depth": "full",
                "estimated_credits": "6.00",
                "settled_credits": "6.00",
            },
        ]
    )

    page_one = engine_service._list_content_runs_for_user(
        fake_db,
        user_id="user-1",
        status="completed",
        limit=1,
    )

    assert page_one.has_more is True
    assert page_one.next_starting_after == "content-new"
    assert [run.run_id for run in page_one.runs] == ["content-new"]

    page_two = engine_service._list_content_runs_for_user(
        fake_db,
        user_id="user-1",
        status="completed",
        limit=1,
        starting_after="content-new",
    )

    assert page_two.has_more is False
    assert page_two.next_starting_after is None
    assert [run.run_id for run in page_two.runs] == ["content-old"]


def test_internal_mcp_create_content_run_reserves_credits_when_enforced(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_execute_ci_run", lambda **kwargs: pytest.fail("CI run should not execute synchronously"))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com/new-page",
            "analysis_depth": "score",
            "idempotency_key": "direct-ci-reserve-1",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()["content_run"]
    assert payload["estimated_credits"] == "3.00"
    assert fake_db.tables["content_runs"][0]["reserved_credits"] == 3.0
    assert fake_db.tables["content_runs"][0]["metadata"]["credits_enforced"] is True
    assert fake_db.tables["usage_events"][0]["event_type"] == "reservation"
    assert fake_db.tables["usage_events"][0]["status"] == "reserved"
    assert fake_db.tables["usage_events"][0]["credit_units"] == 3.0
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "17.00"
    assert fake_db.tables["credit_ledger"][0]["credit_units"] == -3.0
    assert fake_db.tables["credit_ledger"][0]["status"] == "pending"


def test_internal_mcp_create_content_run_denies_when_enforced_credits_are_insufficient(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "2.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com/new-page",
            "analysis_depth": "score",
        },
    )

    assert resp.status_code == 402
    assert resp.json()["detail"]["error"] == "insufficient_credits"
    assert resp.json()["detail"]["required_credits"] == 3.0
    assert resp.json()["detail"]["available_credits"] == 2.0
    assert fake_db.tables["content_runs"] == []
    assert fake_db.tables["credit_ledger"] == []


def test_content_run_worker_endpoint_processes_queued_saved_ci_run(monkeypatch):
    """The internal worker should turn queued MCP CI runs into terminal saved runs."""

    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        tests=[
            {
                "id": "ci-1",
                "user_id": "user-1",
                "name": "Homepage CI",
                "url": "example.com",
                "test_type": "content_intelligence",
                "language": "en",
                "country": "US",
            }
        ],
        runs=[
            {
                "id": "run-1",
                "test_id": "ci-1",
                "user_id": "user-1",
                "status": "queued",
                "explanation": "Content Intelligence run queued.",
                "url": "https://example.com",
                "overall_score": None,
                "overall_band": None,
                "created_at": "2026-06-06T00:00:00+00:00",
                "ca_result": {
                    "mcp": {
                        "source": "mcp",
                        "action": "content_intelligence.runs.create",
                        "analysis_depth": "score",
                        "token_id": "tok-1",
                        "idempotency_key": "idem-1",
                        "queued_at": "2026-06-06T00:00:00+00:00",
                        "queued_by": "mcp",
                    }
                },
            }
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_acquire_managed_run_slot", lambda user_id: None)
    monkeypatch.setattr(engine_service, "_release_managed_run_slot", lambda user_id: None)
    captured = {}

    def fake_execute_ci_run(**kwargs):
        captured["execute_kwargs"] = kwargs
        return {
            "status": "good",
            "explanation": "Content Intelligence is Good.",
            "url": "https://example.com",
            "overall_score": 74,
            "overall_band": "Good",
            "ca_result": {
                "analysis_depth": kwargs["analysis_depth"],
                "trends": {"industry": "SaaS", "trends": []},
                "scores": {"overall_score": 74},
            },
        }

    monkeypatch.setattr(engine_service, "_execute_ci_run", fake_execute_ci_run)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/content-intelligence/runs/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={"worker_id": "worker-1", "limit": 1, "lease_seconds": 900},
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "claimed_count": 1,
        "completed_count": 1,
        "errored_count": 0,
        "skipped_count": 0,
        "completed_run_ids": ["run-1"],
        "errored_run_ids": [],
    }
    assert captured["execute_kwargs"]["analysis_depth"] == "score"
    assert captured["execute_kwargs"]["test_id"] == "ci-1"

    completed = fake_db.tables["runs"][0]
    assert completed["status"] == "good"
    assert completed["overall_score"] == 74
    assert completed["overall_band"] == "Good"
    assert completed["ca_result"]["analysis_depth"] == "score"
    assert completed["ca_result"]["scores"]["overall_score"] == 74
    assert completed["ca_result"]["mcp"]["worker_id"].startswith("worker-1:")
    assert completed["ca_result"]["mcp"]["completed_at"]
    assert any(name == "complete_owned_content_run" for name, _ in fake_db.rpc_calls)


def test_content_run_worker_endpoint_processes_direct_url_content_run(monkeypatch):
    """The internal worker should complete standalone direct-URL CI infrastructure runs."""

    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        content_runs=[
            {
                "id": "content-run-1",
                "user_id": "user-1",
                "test_id": None,
                "action_decision_id": "action-1",
                "source": "mcp",
                "created_by_actor_type": "mcp_token",
                "created_by_actor_id": "tok-1",
                "status": "queued",
                "url": "https://example.com/new-page",
                "language": "et",
                "country": "EE",
                "analysis_depth": "full",
                "estimated_credits": 6.0,
                "settled_credits": 0.0,
                "metadata": {"action_name": "content_intelligence.runs.create"},
            }
        ]
    )
    fake_db.tables["usage_events"].append(
        {
            "id": "usage-1",
            "resource_type": "content_run",
            "resource_id": "content-run-1",
            "status": "estimated",
            "metadata": {},
        }
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_acquire_managed_run_slot", lambda user_id: None)
    monkeypatch.setattr(engine_service, "_release_managed_run_slot", lambda user_id: None)
    captured = {}

    def fake_execute_ci_run(**kwargs):
        captured["execute_kwargs"] = kwargs
        return {
            "status": "good",
            "explanation": "Content Intelligence is Good.",
            "url": "https://example.com/new-page",
            "overall_score": 76,
            "overall_band": "Good",
            "ca_result": {
                "analysis_depth": kwargs["analysis_depth"],
                "trends": {"industry": "SaaS", "trends": []},
                "scores": {"overall_score": 76},
            },
        }

    monkeypatch.setattr(engine_service, "_execute_ci_run", fake_execute_ci_run)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/content-intelligence/runs/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={"worker_id": "worker-1", "limit": 1, "lease_seconds": 900},
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "claimed_count": 1,
        "completed_count": 1,
        "errored_count": 0,
        "skipped_count": 0,
        "completed_run_ids": ["content-run-1"],
        "errored_run_ids": [],
    }
    assert captured["execute_kwargs"]["url"] == "https://example.com/new-page"
    assert captured["execute_kwargs"]["test_id"] is None
    assert captured["execute_kwargs"]["analysis_depth"] == "full"
    assert captured["execute_kwargs"]["language"] == "et"
    assert captured["execute_kwargs"]["country"] == "EE"

    completed = fake_db.tables["content_runs"][0]
    assert completed["status"] == "completed"
    assert completed["overall_score"] == 76
    assert completed["overall_band"] == "Good"
    assert completed["ca_result"]["scores"]["overall_score"] == 76
    assert completed["metadata"]["ci_status"] == "good"
    assert completed["metadata"]["worker_id"].startswith("worker-1:")
    assert completed["completed_at"]
    assert completed["lease_expires_at"] is None
    assert fake_db.tables["usage_events"][0]["status"] == "settled"


def test_content_run_worker_endpoint_settles_enforced_direct_url_content_run(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_acquire_managed_run_slot", lambda user_id: None)
    monkeypatch.setattr(engine_service, "_release_managed_run_slot", lambda user_id: None)

    def fake_execute_ci_run(**kwargs):
        return {
            "status": "good",
            "explanation": "Content Intelligence is Good.",
            "url": kwargs["url"],
            "overall_score": 76,
            "overall_band": "Good",
            "ca_result": {
                "analysis_depth": kwargs["analysis_depth"],
                "trends": {"industry": "SaaS", "trends": []},
                "scores": {"overall_score": 76},
            },
        }

    monkeypatch.setattr(engine_service, "_execute_ci_run", fake_execute_ci_run)

    client = TestClient(engine_service.app)
    create_resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com/new-page",
            "analysis_depth": "score",
            "idempotency_key": "direct-ci-settle-1",
        },
    )
    assert create_resp.status_code == 200
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "17.00"

    process_resp = client.post(
        "/v1/internal/content-intelligence/runs/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={"worker_id": "worker-1", "limit": 1, "lease_seconds": 900},
    )

    assert process_resp.status_code == 200
    assert process_resp.json()["completed_run_ids"] == [fake_db.tables["content_runs"][0]["id"]]
    assert fake_db.tables["content_runs"][0]["status"] == "completed"
    assert fake_db.tables["content_runs"][0]["settled_credits"] == 3.0
    assert fake_db.tables["usage_events"][0]["status"] == "settled"
    assert fake_db.tables["credit_ledger"][0]["status"] == "settled"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "17.00"


@pytest.mark.parametrize("ci_status", ["denied", "site_error"])
def test_content_run_worker_endpoint_releases_enforced_direct_url_content_run_on_non_billable_result(
    monkeypatch,
    ci_status,
):
    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_acquire_managed_run_slot", lambda user_id: None)
    monkeypatch.setattr(engine_service, "_release_managed_run_slot", lambda user_id: None)

    def fake_execute_ci_run(**kwargs):
        return {
            "status": ci_status,
            "explanation": f"Content Intelligence result was {ci_status}.",
            "url": kwargs["url"],
            "overall_score": None,
            "overall_band": ci_status,
            "ca_result": {
                "analysis_depth": kwargs["analysis_depth"],
                "status": ci_status,
                "scores": {},
            },
        }

    monkeypatch.setattr(engine_service, "_execute_ci_run", fake_execute_ci_run)

    client = TestClient(engine_service.app)
    create_resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "tok-1",
            "url": "example.com/blocked-page",
            "analysis_depth": "score",
            "idempotency_key": f"direct-ci-release-{ci_status}",
        },
    )
    assert create_resp.status_code == 200
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "17.00"

    process_resp = client.post(
        "/v1/internal/content-intelligence/runs/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={"worker_id": "worker-1", "limit": 1, "lease_seconds": 900},
    )

    run = fake_db.tables["content_runs"][0]
    assert process_resp.status_code == 200
    assert process_resp.json()["completed_run_ids"] == [run["id"]]
    assert run["status"] == "completed"
    assert run["overall_score"] is None
    assert run["overall_band"] == ci_status
    assert run["settled_credits"] == 0.0
    assert run["metadata"]["ci_status"] == ci_status
    assert run["metadata"]["billing_status"] == "released"
    assert run["metadata"]["released_credits"] == 3.0
    assert fake_db.tables["usage_events"][0]["status"] == "released"
    assert fake_db.tables["credit_ledger"][0]["status"] == "released"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "20.00"


def test_ac_generate_prompts_insufficient_content_returns_manual_prompt_issue(monkeypatch, credits_not_enforced):
    """Low-content extraction is a manual-prompt warning, not a red 400."""

    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-1", "email": "u@example.com", "role": "authenticated"},
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {"http_status": None}})
    monkeypatch.setattr(engine_service, "serialize_for_content_analysis", lambda extraction, url: "too short")

    called = []
    monkeypatch.setattr(engine_service, "generate_ac_prompts", lambda **kw: called.append(kw))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/ac/generate-prompts",
        headers={"Authorization": "Bearer valid-token"},
        json={"url": "https://www.bank.example", "brand_name": "Example Bank"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["prompts"] == []
    assert payload["prompt_generation_issue"] is True
    assert payload["issue_kind"] == "insufficient_content"
    assert "add your own prompts" in payload["issue_message"]
    assert called == []


def test_mcp_token_create_returns_raw_token_once_and_stores_hash(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-mcp", "email": "mcp@example.com", "role": "authenticated"},
    )
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-mcp", "email": "mcp@example.com", "suspended_at": None, "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/mcp/tokens",
        headers={"Authorization": "Bearer valid-token"},
        json={"name": "Claude"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    raw_token = payload["token"]
    assert raw_token.startswith("sw_mcp_live_")
    assert payload["token_record"]["name"] == "Claude"
    stored = fake_db.mcp_tokens[0]
    assert stored["scopes"] == ["runs:read", "tests:read"]
    assert stored["token_hash"] == "sha256:" + hashlib.sha256(raw_token.encode()).hexdigest()
    assert raw_token not in json.dumps(stored)
    assert "token_hash" not in payload["token_record"]


def test_api_key_create_returns_raw_key_once_and_stores_hash(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-api", "email": "api@example.com", "role": "authenticated"},
    )
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-api", "email": "api@example.com", "suspended_at": None, "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/api/keys",
        headers={"Authorization": "Bearer valid-token"},
        json={"name": "Production API"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    raw_key = payload["key"]
    assert raw_key.startswith("sw_api_live_")
    assert payload["key_record"]["name"] == "Production API"
    stored = fake_db.api_keys[0]
    # No scopes in the request means a read-only key.
    assert stored["scopes"] == ["runs:read", "tests:read"]
    assert stored["key_hash"] == "sha256:" + hashlib.sha256(raw_key.encode()).hexdigest()
    assert raw_key not in json.dumps(stored)
    assert "key_hash" not in payload["key_record"]


def test_api_key_create_rejects_write_scope_when_disabled(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_API_KEY_WRITE_SCOPES", False, raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-api", "email": "api@example.com", "role": "authenticated"},
    )
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-api", "email": "api@example.com", "suspended_at": None, "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/api/keys",
        headers={"Authorization": "Bearer valid-token"},
        json={"name": "Automation", "scopes": ["runs:read", "visibility:runs:create"]},
    )

    assert resp.status_code == 400
    assert resp.json()["detail"]["reason"] == "api_write_keys_disabled"
    assert fake_db.api_keys == []


def test_api_page_serialization_accepts_scoped_api_key(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    raw_key = engine_service.generate_api_key()
    fake_db = _FakeSupabaseClient(
        [],
        api_keys=[{
            "id": "api-key-1",
            "user_id": "user-api",
            "name": "Automation",
            "key_hash": engine_service.hash_api_key(raw_key),
            "scopes": ["pages:content:serialize"],
            "status": "active",
            "revoked_at": None,
            "expires_at": None,
        }],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    captured = {}

    def fake_serialize(supabase_client, user_info, **kwargs):
        captured["user_info"] = dict(user_info)
        captured["kwargs"] = dict(kwargs)
        return {
            "url": kwargs["url"],
            "content_view": "Title: Sleepwalker",
            "content_view_chars": 18,
            "content_view_truncated": False,
        }

    monkeypatch.setattr(engine_service, "_serialize_page_content_for_user", fake_serialize)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/pages/content/serialize",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"url": "https://www.acme-outdoor.example", "max_chars": 1000},
    )

    assert resp.status_code == 200
    assert resp.json()["serialization"]["content_view"] == "Title: Sleepwalker"
    assert captured["user_info"]["user_id"] == "user-api"
    assert captured["user_info"]["api_key_id"] == "api-key-1"
    assert captured["user_info"]["actor_type"] == "api_key"
    assert captured["kwargs"]["audit_endpoint"] == "api_pages_content_serialize"
    assert fake_db.api_keys[0]["last_used_at"]
    assert fake_db.api_audit_events[-1]["success"] is True


def test_api_key_rate_limit_blocks_before_endpoint_work(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "API_KEY_RATE_LIMIT_PER_HOUR", 1, raising=False)
    raw_key = engine_service.generate_api_key()
    fake_db = _FakeSupabaseClient(
        [],
        api_keys=[{
            "id": "api-key-1",
            "user_id": "user-api",
            "name": "Automation",
            "key_hash": engine_service.hash_api_key(raw_key),
            "scopes": ["pages:content:serialize"],
            "status": "active",
            "revoked_at": None,
            "expires_at": None,
        }],
        api_audit_events=[{
            "id": "api-audit-existing",
            "key_id": "api-key-1",
            "user_id": "user-api",
            "endpoint": "/v1/pages/content/serialize",
            "method": "POST",
            "success": True,
            "created_at": "2999-01-01T00:00:00+00:00",
        }],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        engine_service,
        "_serialize_page_content_for_user",
        lambda *args, **kwargs: pytest.fail("rate-limited API key should not reach endpoint work"),
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/pages/content/serialize",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"url": "https://www.acme-outdoor.example", "max_chars": 1000},
    )

    assert resp.status_code == 429
    assert resp.json()["detail"] == {"error": "rate_limited", "limit_per_hour": 1}
    assert fake_db.api_audit_events[-1]["success"] is False
    assert fake_db.api_audit_events[-1]["error_code"] == "rate_limited"


def test_api_key_rate_limit_ignores_prior_rate_limited_rows(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "API_KEY_RATE_LIMIT_PER_HOUR", 1, raising=False)
    raw_key = engine_service.generate_api_key()
    fake_db = _FakeSupabaseClient(
        [],
        api_keys=[{
            "id": "api-key-1",
            "user_id": "user-api",
            "name": "Automation",
            "key_hash": engine_service.hash_api_key(raw_key),
            "scopes": ["pages:content:serialize"],
            "status": "active",
            "revoked_at": None,
            "expires_at": None,
        }],
        api_audit_events=[{
            "id": "api-audit-rate-limited",
            "key_id": "api-key-1",
            "user_id": "user-api",
            "endpoint": "/v1/pages/content/serialize",
            "method": "POST",
            "success": False,
            "error_code": "rate_limited",
            "created_at": "2999-01-01T00:00:00+00:00",
        }],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        engine_service,
        "_serialize_page_content_for_user",
        lambda supabase_client, user_info, **kwargs: {
            "url": kwargs["url"],
            "content_view": "Title: Sleepwalker",
            "content_view_chars": 18,
            "content_view_truncated": False,
        },
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/pages/content/serialize",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"url": "https://www.acme-outdoor.example", "max_chars": 1000},
    )

    assert resp.status_code == 200
    assert resp.json()["serialization"]["content_view"] == "Title: Sleepwalker"
    assert fake_db.api_audit_events[-1]["success"] is True


def test_api_list_tests_accepts_scoped_api_key_and_excludes_tm(monkeypatch):
    raw_key = engine_service.generate_api_key()
    fake_db = _FakeSupabaseClient(
        [
            {
                "id": "ci-test",
                "user_id": "user-api",
                "name": "CI",
                "url": "https://example.com",
                "test_type": "content_intelligence",
                "status": "active",
                "brand_name": "Example",
                "created_at": "2026-06-07T10:00:00+00:00",
            },
            {
                "id": "tm-test",
                "user_id": "user-api",
                "name": "TM",
                "url": "https://example.com",
                "test_type": "technical_monitoring",
                "status": "active",
                "created_at": "2026-06-07T09:00:00+00:00",
            },
        ],
        api_keys=[{
            "id": "api-key-1",
            "user_id": "user-api",
            "name": "Automation",
            "key_hash": engine_service.hash_api_key(raw_key),
            "scopes": ["tests:read"],
            "status": "active",
            "revoked_at": None,
            "expires_at": None,
        }],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/tests?limit=10",
        headers={"Authorization": f"Bearer {raw_key}"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert [test["id"] for test in payload["tests"]] == ["ci-test"]
    assert payload["excluded_test_types"] == ["technical_monitoring"]


def test_api_reports_by_url_accepts_runs_scope(monkeypatch):
    from datetime import datetime, timezone

    created_at = datetime.now(timezone.utc).isoformat()
    raw_key = engine_service.generate_api_key()
    fake_db = _FakeSupabaseClient(
        [
            {
                "id": "ac-test",
                "user_id": "user-api",
                "name": "AC",
                "url": "https://www.example.com/page",
                "test_type": "ai_citations",
                "status": "active",
                "brand_name": "Example",
                "created_at": created_at,
            },
        ],
        runs=[{
            "id": "run-1",
            "user_id": "user-api",
            "test_id": "ac-test",
            "status": "completed",
            "url": "https://www.example.com/page",
            "ca_result": {"summary": {"mention_rate": 100}},
            "created_at": created_at,
        }],
        api_keys=[{
            "id": "api-key-1",
            "user_id": "user-api",
            "name": "Automation",
            "key_hash": engine_service.hash_api_key(raw_key),
            "scopes": ["runs:read"],
            "status": "active",
            "revoked_at": None,
            "expires_at": None,
        }],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/reports/by-url?url=https://example.com/page&limit=1",
        headers={"Authorization": f"Bearer {raw_key}"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["match_count"] == 1
    assert payload["matches"][0]["test"]["id"] == "ac-test"
    assert payload["matches"][0]["runs"][0]["run_id"] == "run-1"


def test_api_usage_returns_credit_summary_without_plan_fields(monkeypatch):
    from datetime import datetime, timedelta, timezone

    active_grant_expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()

    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-1", "email": "user@example.com", "role": "authenticated"},
    )
    fake_db = _VisibilityFakeClient(
        profiles=[
            {
                "id": "user-1",
                "email": "user@example.com",
                "suspended_at": None,
                "suspended_reason": None,
            }
        ],
        credit_grants=[
            {
                "id": "grant-active",
                "user_id": "user-1",
                "source": "manual",
                "credit_units": "10.00",
                "remaining_credit_units": "4.50",
                "expires_at": active_grant_expires_at,
                "created_at": "2026-06-01T10:00:00+00:00",
            },
            {
                "id": "grant-expired",
                "user_id": "user-1",
                "source": "manual",
                "credit_units": "100.00",
                "remaining_credit_units": "99.00",
                "expires_at": "2026-01-01T00:00:00+00:00",
                "created_at": "2026-01-01T10:00:00+00:00",
            },
            {
                "id": "grant-other",
                "user_id": "other",
                "source": "manual",
                "credit_units": "100.00",
                "remaining_credit_units": "100.00",
                "expires_at": None,
                "created_at": "2026-06-01T10:00:00+00:00",
            },
        ],
        credit_ledger=[
            {
                "id": "ledger-1",
                "user_id": "user-1",
                "created_at": "2026-06-07T12:00:00+00:00",
                "action_name": "visibility.runs.create",
                "entry_type": "reservation",
                "credit_units": "-1.00",
                "status": "settled",
                "run_id": "run-1",
                "reservation_id": "res-1",
                "metadata": {"internal": "not returned"},
            },
            {
                "id": "ledger-other",
                "user_id": "other",
                "created_at": "2026-06-07T12:00:00+00:00",
                "action_name": "visibility.runs.create",
                "entry_type": "reservation",
                "credit_units": "-99.00",
                "status": "settled",
                "run_id": "run-other",
            },
        ],
        usage_events=[
            {
                "id": "usage-event-1",
                "user_id": "user-1",
                "created_at": "2026-06-07T12:00:01+00:00",
                "source": "api",
                "actor_type": "api_key",
                "action_name": "visibility.runs.create",
                "resource_type": "visibility_run",
                "resource_id": "run-1",
                "event_type": "reservation",
                "raw_units": 1,
                "credit_units": "1.00",
                "provider": "perplexity",
                "platform": "perplexity",
                "model": None,
                "prompt_count": 1,
                "probe_count": 1,
                "status": "settled",
                "metadata": {"internal": "not returned"},
            },
            {
                "id": "usage-event-other",
                "user_id": "other",
                "created_at": "2026-06-07T12:00:01+00:00",
                "source": "api",
                "actor_type": "api_key",
                "action_name": "visibility.runs.create",
                "resource_type": "visibility_run",
                "resource_id": "run-other",
                "event_type": "reservation",
                "raw_units": 99,
                "credit_units": "99.00",
                "status": "settled",
            },
            {
                "id": "usage-event-estimated",
                "user_id": "user-1",
                "created_at": "2026-06-07T12:00:02+00:00",
                "source": "mcp",
                "actor_type": "mcp_token",
                "action_name": "content_intelligence.runs.create",
                "resource_type": "content_run",
                "resource_id": "content-run-1",
                "event_type": "estimated",
                "raw_units": 1,
                "credit_units": "3.00",
                "status": "estimated",
            },
        ],
    )
    selected = []
    original_table = fake_db.table

    def recording_table(name):
        table = original_table(name)
        original_select = table.select

        def select(fields):
            selected.append((name, fields))
            return original_select(fields)

        table.select = select
        return table

    fake_db.table = recording_table
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/usage?recent_limit=5",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["profile"] == {"user_id": "user-1"}
    assert "legacy_usage" not in payload
    # The legacy usage table and the dropped billing columns are never read.
    dropped_columns = {
        "plan", "stripe_customer_id", "stripe_subscription_id", "subscription_status",
        "trial_ends_at", "current_period_start", "current_period_end",
        "cancel_at_period_end", "cancel_at", "slack_webhook",
    }
    assert all(name != "usage" for name, _ in selected)
    for name, fields in selected:
        if name == "profiles":
            assert not {column.strip() for column in fields.split(",")} & dropped_columns
    assert payload["credits"]["available_credit_units"] == "4.50"
    assert payload["credits"]["used_credit_units"] == "1.00"
    assert payload["credits"]["active_grant_count"] == 1
    assert [grant["id"] for grant in payload["credits"]["active_grants"]] == ["grant-active"]
    assert payload["recent_credit_ledger"][0]["id"] == "ledger-1"
    assert payload["recent_credit_ledger"][0]["credit_units"] == "-1.00"
    assert "metadata" not in payload["recent_credit_ledger"][0]
    usage_event = next(
        event for event in payload["recent_usage_events"] if event["id"] == "usage-event-1"
    )
    assert usage_event["credit_units"] == "1.00"
    assert "metadata" not in usage_event
    assert payload["billing_state"]["read_endpoint_metered"] is False


def test_api_activity_returns_unified_recent_run_timeline(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-1", "email": "user@example.com", "role": "authenticated"},
    )
    fake_db = _VisibilityFakeClient(
        profiles=[
            {
                "id": "user-1",
                "email": "user@example.com",
                "suspended_at": None,
                "suspended_reason": None,
            }
        ],
        tests=[
            {
                "id": "ci-test",
                "user_id": "user-1",
                "name": "Homepage",
                "url": "https://example.com",
                "test_type": "content_intelligence",
                "status": "active",
                "brand_name": "Example",
                "created_at": "2026-06-01T10:00:00+00:00",
            },
            {
                "id": "tm-test",
                "user_id": "user-1",
                "name": "TM",
                "url": "https://example.com",
                "test_type": "technical_monitoring",
                "status": "active",
                "created_at": "2026-06-01T09:00:00+00:00",
            },
        ],
        runs=[
            {
                "id": "saved-run-1",
                "user_id": "user-1",
                "test_id": "ci-test",
                "status": "completed",
                "url": "https://example.com",
                "created_at": "2026-06-07T12:01:00+00:00",
                "overall_score": 81,
                "overall_band": "Good",
                "ca_result": {
                    "scores": {
                        "overall_score": 81,
                        "overall_band": "Good",
                        "sufficiency": {"score": 80},
                        "freshness": {"score": 78},
                    },
                    "trends": {"industry": "Example software"},
                },
            },
            {
                "id": "tm-run-1",
                "user_id": "user-1",
                "test_id": "tm-test",
                "status": "completed",
                "url": "https://example.com",
                "created_at": "2026-06-07T12:05:00+00:00",
            },
        ],
        visibility_runs=[
            {
                "id": "visibility-run-1",
                "user_id": "user-1",
                "status": "completed",
                "source": "api",
                "created_at": "2026-06-07T12:02:00+00:00",
                "started_at": "2026-06-07T12:02:05+00:00",
                "completed_at": "2026-06-07T12:02:30+00:00",
                "url": "https://example.com",
                "target_entity": "Example",
                "requested_probe_count": 4,
                "queued_probe_count": 0,
                "running_probe_count": 0,
                "succeeded_probe_count": 4,
                "errored_probe_count": 0,
                "cancelled_probe_count": 0,
                "estimated_credits": "4.00",
                "settled_credits": "4.00",
                "summary": {"mention_rate": 50, "overall_score": None, "overall_band": None},
            }
        ],
        content_runs=[
            {
                "id": "content-run-1",
                "user_id": "user-1",
                "status": "completed",
                "source": "mcp",
                "created_at": "2026-06-07T12:03:00+00:00",
                "completed_at": "2026-06-07T12:03:30+00:00",
                "url": "https://example.com/new",
                "analysis_depth": "score",
                "overall_score": 77,
                "overall_band": "Good",
                "estimated_credits": "3.00",
                "settled_credits": "0.00",
            }
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/activity?limit=5",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["limit"] == 5
    assert [item["kind"] for item in payload["items"]] == [
        "content_run",
        "visibility_run",
        "saved_test_run",
    ]
    assert payload["items"][0]["detail_endpoint"] == "/v1/content-intelligence/runs/content-run-1"
    assert payload["items"][1]["result_endpoint"] == "/v1/visibility/runs/visibility-run-1?include_probes=true&include_results=true"
    assert payload["items"][1]["summary"]["mention_rate"] == 50
    assert payload["items"][1]["summary"]["overall_score"] == 50
    assert payload["items"][1]["summary"]["overall_band"] == "Good"
    assert payload["items"][2]["detail_endpoint"] == "/v1/tests/ci-test"
    assert payload["items"][2]["source"] == "saved_test"
    assert payload["items"][2]["summary"]["overall_score"] == 81

    visibility_only = client.get(
        "/v1/activity?kind=visibility_run&limit=5",
        headers={"Authorization": "Bearer valid-token"},
    )
    assert visibility_only.status_code == 200
    assert [item["kind"] for item in visibility_only.json()["items"]] == ["visibility_run"]

    invalid = client.get(
        "/v1/activity?kind=unknown",
        headers={"Authorization": "Bearer valid-token"},
    )
    assert invalid.status_code == 400


def test_mcp_token_create_rejects_write_scope_when_disabled(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_MCP_WRITE_TOKEN_SCOPES", False, raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-mcp", "email": "mcp@example.com", "role": "authenticated"},
    )
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-mcp", "email": "mcp@example.com", "suspended_at": None, "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/mcp/tokens",
        headers={"Authorization": "Bearer valid-token"},
        json={"name": "Automation", "scopes": ["tests:read", "runs:read", "runs:write"]},
    )

    assert resp.status_code == 400
    assert resp.json()["detail"]["reason"] == "mcp_write_tokens_disabled"
    assert fake_db.mcp_tokens == []


def test_mcp_token_create_accepts_explicit_write_scope_when_enabled(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "ENABLE_MCP_WRITE_TOKEN_SCOPES", True, raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-mcp", "email": "mcp@example.com", "role": "authenticated"},
    )
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-mcp", "email": "mcp@example.com", "suspended_at": None, "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/mcp/tokens",
        headers={"Authorization": "Bearer valid-token"},
        json={"name": "Automation", "scopes": ["tests:read", "runs:read", "visibility:runs:create"]},
    )

    assert resp.status_code == 200
    assert fake_db.mcp_tokens[0]["scopes"] == ["runs:read", "tests:read", "visibility:runs:create"]
    assert resp.json()["token_record"]["scopes"] == ["runs:read", "tests:read", "visibility:runs:create"]


def test_mcp_token_revoke_is_owner_scoped(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {"sub": "user-mcp", "email": "mcp@example.com", "role": "authenticated"},
    )
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-mcp", "email": "mcp@example.com", "suspended_at": None, "suspended_reason": None,
    }], mcp_tokens=[{
        "id": "00000000-0000-4000-8000-000000000101",
        "user_id": "user-mcp",
        "name": "Claude",
        "token_prefix": "sw_mcp_live_abc12345",
        "token_hash": "sha256:redacted",
        "scopes": ["tests:read", "runs:read"],
        "status": "active",
        "created_at": "2026-05-23T21:30:00+00:00",
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post("/v1/mcp/tokens/00000000-0000-4000-8000-000000000101/revoke", headers={"Authorization": "Bearer valid-token"})

    assert resp.status_code == 200
    assert fake_db.mcp_tokens[0]["status"] == "revoked"
    assert fake_db.mcp_tokens[0]["revoked_at"]
    assert resp.json()["tokens"][0]["id"] == "00000000-0000-4000-8000-000000000101"
    assert "token_hash" not in resp.json()["tokens"][0]

    foreign = {**fake_db.mcp_tokens[0], "id": "00000000-0000-4000-8000-000000000102", "user_id": "other-user",
               "status": "active", "revoked_at": None}
    fake_db.mcp_tokens.append(dict(foreign))
    resp = client.post("/v1/mcp/tokens/00000000-0000-4000-8000-000000000102/revoke", headers={"Authorization": "Bearer valid-token"})
    assert resp.status_code == 404
    assert fake_db.mcp_tokens[1] == foreign


def test_internal_mcp_endpoints_require_internal_secret(monkeypatch):

    client = TestClient(engine_service.app)
    resp = client.post("/v1/internal/mcp/tests/list", json={"user_id": "user-1", "limit": 5})

    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid internal MCP secret"
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["pragma"] == "no-cache"


def test_internal_mcp_auth_happens_before_body_validation(monkeypatch):

    client = TestClient(engine_service.app)
    resp = client.post("/v1/internal/mcp/tests/list", json={})

    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid internal MCP secret"


def test_internal_mcp_list_tests_is_ci_ac_only(monkeypatch):
    fake_db = _FakeSupabaseClient([
        {
            "id": "ci-1",
            "user_id": "user-1",
            "url": "https://example.com/ci",
            "test_type": "content_intelligence",
            "created_at": "2026-05-02T00:00:00+00:00",
        },
        {
            "id": "ac-1",
            "user_id": "user-1",
            "url": "https://example.com/ac",
            "test_type": "ai_citations",
            "brand_name": "Example",
            "ai_platforms": "all",
            "competitors": ["CompetitorX", "CompetitorY"],
            "language": "en",
            "country": "US",
            "created_at": "2026-05-03T00:00:00+00:00",
        },
        {
            "id": "tm-1",
            "user_id": "user-1",
            "url": "https://example.com/tm",
            "test_type": "technical_monitoring",
            "created_at": "2026-05-04T00:00:00+00:00",
        },
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/tests/list",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "limit": 10},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert [row["id"] for row in data["tests"]] == ["ac-1", "ci-1"]
    assert data["tests"][0]["url"] == "https://example.com/ac"
    assert data["tests"][0]["competitors"] == ["CompetitorX", "CompetitorY"]
    assert data["tests"][0]["language"] == "en"
    assert data["tests"][0]["country"] == "US"
    assert data["excluded_test_types"] == ["technical_monitoring"]


def test_internal_mcp_reports_by_url_matches_normalized_owned_tests(monkeypatch):
    from datetime import datetime, timedelta, timezone

    recent = datetime.now(timezone.utc) - timedelta(days=2)
    fake_db = _FakeSupabaseClient(
        [
            {
                "id": "ci-1",
                "user_id": "user-1",
                "name": "CI Page",
                "url": "https://www.example.com/path/",
                "test_type": "content_intelligence",
                "language": "en",
                "country": "US",
                "created_at": "2026-05-01T00:00:00+00:00",
            },
            {
                "id": "ac-1",
                "user_id": "user-1",
                "name": "AC Page",
                "url": "example.com/path",
                "test_type": "ai_citations",
                "brand_name": "Example",
                "competitors": ["CompetitorX"],
                "created_at": "2026-05-02T00:00:00+00:00",
            },
            {
                "id": "other-user-ci",
                "user_id": "user-2",
                "url": "https://www.example.com/path/",
                "test_type": "content_intelligence",
                "created_at": "2026-05-03T00:00:00+00:00",
            },
        ],
        runs=[
            {
                "id": "run-ci",
                "test_id": "ci-1",
                "user_id": "user-1",
                "status": "good",
                "url": "https://www.example.com/path",
                "ca_result": {"scores": {"overall_score": 81, "overall_band": "Good", "page_type": "solution_page"}},
                "overall_score": 81,
                "overall_band": "Good",
                "created_at": recent.isoformat(),
            },
            {
                "id": "run-ac",
                "test_id": "ac-1",
                "user_id": "user-1",
                "status": "completed",
                "url": "https://example.com/path",
                "ca_result": {"results": []},
                "created_at": recent.isoformat(),
            },
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/reports/by-url",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "https://example.com/path", "test_type": "content_intelligence"},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["match_count"] == 1
    assert data["days"] == 90
    assert data["limit"] == 5
    match = data["matches"][0]
    assert match["test"]["id"] == "ci-1"
    assert match["test"]["match_type"] == "normalized_url"
    assert match["runs"][0]["run_id"] == "run-ci"
    assert match["runs"][0]["test_type"] == "content_intelligence"
    assert "ca_result" not in match["runs"][0]
    assert "mcp_view" not in match["runs"][0]


def test_internal_mcp_run_route_is_not_exposed(monkeypatch):
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: (_ for _ in ()).throw(AssertionError("db called")))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/tests/tm-1/run",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1"},
    )

    assert resp.status_code == 404


def test_internal_mcp_results_return_compact_history_without_raw_payload(monkeypatch):
    from datetime import datetime, timedelta, timezone

    recent = datetime.now(timezone.utc) - timedelta(days=1)
    fake_db = _FakeSupabaseClient(
        [
            {
                "id": "00000000-0000-4000-8000-000000000101",
                "user_id": "user-1",
                "url": "https://example.com/ac",
                "test_type": "ai_citations",
                "brand_name": "Example",
                "ai_platforms": "openai",
                "competitors": ["CompetitorX"],
                "language": "nl",
                "country": "NL",
            },
        ],
        runs=[
            {
                "id": "run-1",
                "test_id": "00000000-0000-4000-8000-000000000101",
                "user_id": "user-1",
                "status": "completed",
                "explanation": "ok",
                "url": "https://example.com/ac",
                "ca_result": {"results": [{"prompt": "p", "response_text": "raw provider body", "competitor_mentions": {"in_body": ["CompetitorX"]}}]},
                "created_at": recent.isoformat(),
            },
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/tests/00000000-0000-4000-8000-000000000101/results",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "limit": 5},
    )

    assert resp.status_code == 200
    run = resp.json()["runs"][0]
    assert resp.json()["test"]["competitors"] == ["CompetitorX"]
    assert resp.json()["test"]["language"] == "nl"
    assert resp.json()["test"]["country"] == "NL"
    assert run["run_id"] == "run-1"
    assert run["test_type"] == "ai_citations"
    assert run["competitors"] == ["CompetitorX"]
    assert run["competitor_mentions_top_10"][0]["name"] == "CompetitorX"
    assert "ca_result" not in run
    assert "mcp_view" not in run
    assert "response_text" not in str(run)
    assert resp.json()["days"] == 30
    assert resp.json()["limit"] == 5


def test_internal_mcp_results_honor_limit_and_exclude_old_runs(monkeypatch):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    runs = []
    for idx in range(7):
        runs.append({
            "id": f"run-{idx}",
            "test_id": "00000000-0000-4000-8000-000000000101",
            "user_id": "user-1",
            "status": "completed",
            "url": "https://example.com/ci",
            "ca_result": {"scores": {"overall_score": 80 - idx}},
            "overall_score": 80 - idx,
            "created_at": (now - timedelta(days=idx)).isoformat(),
        })
    runs.append({
        "id": "old-run",
        "test_id": "00000000-0000-4000-8000-000000000101",
        "user_id": "user-1",
        "status": "completed",
        "url": "https://example.com/ci",
        "ca_result": {"scores": {"overall_score": 10}},
        "overall_score": 10,
        "created_at": (now - timedelta(days=45)).isoformat(),
    })
    fake_db = _FakeSupabaseClient(
        [{"id": "00000000-0000-4000-8000-000000000101", "user_id": "user-1", "url": "https://example.com/ci", "test_type": "content_intelligence"}],
        runs=runs,
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/tests/00000000-0000-4000-8000-000000000101/results",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "limit": 1},
    )

    assert resp.status_code == 200
    ids = [run["run_id"] for run in resp.json()["runs"]]
    assert ids == ["run-0"]
    assert resp.json()["limit"] == 1
    assert "old-run" not in ids

    # Isolate the date predicate from the result limit: every row is too old.
    for row in fake_db.runs:
        row["created_at"] = (now - timedelta(days=45)).isoformat()
    resp = client.post(
        "/v1/internal/mcp/tests/00000000-0000-4000-8000-000000000101/results",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "limit": 5},
    )
    assert resp.status_code == 200
    assert resp.json()["runs"] == []


def test_internal_mcp_run_result_omits_ca_result_and_exposes_prompt_response_handles(monkeypatch):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{"id": "ac-1", "user_id": "user-1", "name": "AC", "url": "https://example.com", "test_type": "ai_citations", "brand_name": "Example"}],
        runs=[{"id": "00000000-0000-4000-8000-000000000102", "test_id": "ac-1", "user_id": "user-1", "status": "completed", "url": "https://example.com", "created_at": now.isoformat(), "ca_result": {"results": [{"platform": "openai", "prompt": "p", "response_text": "long provider body", "mentioned": True}]}}],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/by-id/00000000-0000-4000-8000-000000000102",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1"},
    )

    assert resp.status_code == 200
    run = resp.json()["run"]
    assert "ca_result" not in run
    prompt_result = run["mcp_view"]["prompt_results"][0]
    assert prompt_result["result_index"] == 0
    assert prompt_result["response_excerpt"] == "long provider body"
    assert prompt_result["has_response_text"] is True
    assert "response_text" not in prompt_result


def test_internal_mcp_run_result_returns_clear_not_found_for_missing_run(monkeypatch):
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a: None)

    class _RaisingTable:
        def select(self, *_args, **_kwargs):
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def single(self):
            return self

        def execute(self):
            raise Exception("PGRST116: JSON object requested, multiple (or no) rows returned")

    class _RaisingClient:
        def table(self, _name):
            return _RaisingTable()

    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _RaisingClient())

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/by-id/missing-run",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1"},
    )

    assert resp.status_code == 404
    assert resp.json()["detail"] == "Run not found"


def test_internal_mcp_prompt_response_returns_one_capped_response(monkeypatch):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{"id": "ac-1", "user_id": "user-1", "name": "AC", "url": "https://example.com", "test_type": "ai_citations", "brand_name": "Example"}],
        runs=[{"id": "00000000-0000-4000-8000-000000000102", "test_id": "ac-1", "user_id": "user-1", "status": "completed", "url": "https://example.com", "created_at": now.isoformat(), "ca_result": {"results": [{"platform": "openai", "prompt": "p0", "response_text": "first"}, {"platform": "openai", "prompt": "p1", "response_text": "abcdefghijklmnopqrstuvwxyz", "citations": ["https://example.com/a"]}]}}],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/00000000-0000-4000-8000-000000000102/prompt-response",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "platform": "openai", "prompt_index": 1, "offset": 2, "max_chars": 5, "include_citations": False},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["result_index"] == 1
    assert data["prompt"] == "p1"
    assert data["response_text"] == "cdefg"
    assert data["response_text_truncated"] is True
    assert data["next_offset"] == 7
    assert data["citation_count"] == 1
    assert "citations" not in data


def test_internal_mcp_prompt_response_accepts_prompt_index_without_platform(monkeypatch):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{"id": "ac-1", "user_id": "user-1", "name": "AC", "url": "https://example.com", "test_type": "ai_citations", "brand_name": "Example"}],
        runs=[{"id": "00000000-0000-4000-8000-000000000102", "test_id": "ac-1", "user_id": "user-1", "status": "completed", "url": "https://example.com", "created_at": now.isoformat(), "ca_result": {"results": [{"platform": "openai", "prompt": "p0", "response_text": "first"}, {"platform": "perplexity", "prompt": "p1", "response_text": "second"}]}}],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/00000000-0000-4000-8000-000000000102/prompt-response",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "prompt_index": 1},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["result_index"] == 1
    assert data["platform"] == "perplexity"
    assert data["response_text"] == "second"


def test_internal_mcp_summaries_include_triage_fields_and_previous_run(monkeypatch):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{
            "id": "ac-1",
            "user_id": "user-1",
            "name": "AC",
            "url": "https://example.com",
            "test_type": "ai_citations",
            "brand_name": "Example",
            "ai_platforms": "openai",
            "competitors": ["CompetitorX"],
            "language": "de",
            "country": "DE",
        }],
        runs=[
            {
                "id": "run-new",
                "test_id": "ac-1",
                "user_id": "user-1",
                "status": "completed",
                "url": "https://example.com",
                "created_at": now.isoformat(),
                "ca_result": {"competitors": ["CompetitorX"], "results": [{"platform": "openai", "prompt": "p", "response_text": "No mention", "mentioned": False, "competitor_mentions": {"in_body": ["CompetitorX"]}}]},
            },
            {
                "id": "run-prev",
                "test_id": "ac-1",
                "user_id": "user-1",
                "status": "completed",
                "url": "https://example.com",
                "created_at": (now - timedelta(days=2)).isoformat(),
                "ca_result": {"competitors": ["CompetitorX"], "results": [{"platform": "openai", "prompt": "p", "response_text": "Example mentioned", "mentioned": True}]},
            },
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/summaries",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "days": 30, "limit": 5, "test_id": "ac-1"},
    )

    assert resp.status_code == 200
    summary = resp.json()["summaries"][0]
    assert summary["run_id"] == "run-new"
    assert summary["previous_run_id"] == "run-prev"
    assert summary["mention_rate"] == 0
    assert summary["delta_mention_rate"] == -100
    assert summary["platform_rates"] == {"openai": 0}
    assert summary["platform_deltas"] == {"openai": -100}
    assert summary["test_type_label"] == "AI Visibility"
    assert summary["url"] == "https://example.com"
    assert summary["brand_name"] == "Example"
    assert summary["ai_platforms"] == "openai"
    assert summary["competitors"] == ["CompetitorX"]
    assert summary["language"] == "de"
    assert summary["country"] == "DE"
    assert summary["visibility_metrics"]["brand_in_body_count"] == 0
    assert summary["visibility_metrics"]["exact_url_in_citations_count"] == 0
    assert summary["visibility_metrics"]["domain_in_citations_count"] == 0
    assert summary["top_competitor"] == "CompetitorX"
    assert summary["competitor_mentions_top_10"] == [{"name": "CompetitorX", "total_mentions": 1, "in_body": 1, "in_citations": 0}]
    assert summary["meaningful_change"] is True
    assert "openai visibility dropped to 0" in summary["meaningful_change_reasons"]


def test_internal_mcp_ci_summaries_include_market_and_classification_metadata(monkeypatch):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{
            "id": "ci-1",
            "user_id": "user-1",
            "name": "CI",
            "url": "https://example.com/ci",
            "test_type": "content_intelligence",
            "language": "en",
            "country": "GB",
        }],
        runs=[{
            "id": "run-ci",
            "test_id": "ci-1",
            "user_id": "user-1",
            "status": "good",
            "url": "https://example.com/ci",
            "created_at": now.isoformat(),
            "overall_score": 82,
            "overall_band": "Good",
            "ca_result": {
                "scores": {
                    "overall_score": 82,
                    "overall_band": "Good",
                    "page_type": "solution_page",
                    "sufficiency": {"score": 80, "verdict": "strong", "reasoning": "long depth reasoning"},
                    "freshness": {"score": 75, "reasoning": "long freshness reasoning"},
                },
                "trends": {"industry": "healthcare analytics"},
            },
        }],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/summaries",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "days": 30, "limit": 5, "test_id": "ci-1"},
    )

    assert resp.status_code == 200
    summary = resp.json()["summaries"][0]
    assert summary["url"] == "https://example.com/ci"
    assert summary["language"] == "en"
    assert summary["country"] == "GB"
    assert summary["page_type"] == "solution_page"
    assert summary["industry"] == "healthcare analytics"
    assert summary["overall_score"] == 82
    assert summary["content_depth_score"] == 80
    assert summary["content_depth_verdict"] == "strong"
    assert summary["freshness_score"] == 75
    assert "reasoning" not in str(summary).lower()


def test_internal_mcp_consistent_recommendations_groups_repeated_ci_actions(monkeypatch):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{"id": "ci-1", "user_id": "user-1", "name": "CI", "url": "https://example.com/ci", "test_type": "content_intelligence", "language": "en", "country": "US"}],
        runs=[
            {"id": "run-1", "test_id": "ci-1", "user_id": "user-1", "status": "good", "created_at": now.isoformat(), "ca_result": {"scores": {"trend_scores": [{"canonical_id": "trend-a", "topic": "AI evidence", "recommendation": "Add AI evidence section", "coverage_score": 20, "relevance_score": 90}]}}},
            {"id": "run-2", "test_id": "ci-1", "user_id": "user-1", "status": "good", "created_at": (now - timedelta(days=1)).isoformat(), "ca_result": {"scores": {"trend_scores": [{"canonical_id": "trend-a", "topic": "AI evidence", "recommendation": "Add AI evidence examples", "coverage_score": 30, "relevance_score": 80}]}}},
            {"id": "run-3", "test_id": "ci-1", "user_id": "user-1", "status": "good", "created_at": (now - timedelta(days=2)).isoformat(), "ca_result": {"scores": {"top_recommendations": ["One-off recommendation"]}}},
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/recommendations/consistent",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "test_id": "ci-1", "limit": 3, "min_frequency": 2},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["runs_analyzed"] == 3
    item = data["consistent_recommendations"][0]
    assert item["key"] == "trend a"
    assert item["frequency"] == 2
    assert item["average_coverage"] == 25
    assert item["average_relevance"] == 85


def test_internal_mcp_consistent_recommendations_explains_insufficient_history(monkeypatch):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fake_db = _FakeSupabaseClient(
        [{"id": "ci-1", "user_id": "user-1", "name": "CI", "url": "https://example.com/ci", "test_type": "content_intelligence"}],
        runs=[{"id": "run-1", "test_id": "ci-1", "user_id": "user-1", "status": "good", "created_at": now.isoformat(), "ca_result": {"scores": {"top_recommendations": ["Only one run"]}}}],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/recommendations/consistent",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "test_id": "ci-1", "limit": 5, "min_frequency": 2},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["runs_analyzed"] == 1
    assert data["enough_history"] is False
    assert data["consistent_recommendations"] == []
    assert "At least 2 runs are needed" in data["message"]














def test_run_managed_ci_persists_ci_fields(monkeypatch, credits_not_enforced):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-2",
        "email": "ci@example.com",
    })

    fake_db = _FakeSupabaseClient([
        {
            "id": "00000000-0000-4000-8000-000000000101",
            "user_id": "user-2",
            "url": "example.com/content",
            "rule": None,
            "extraction_mode": "ssr",
            "test_type": "content_intelligence",
        }
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    monkeypatch.setattr(engine_service, "_execute_ci_run", lambda **kwargs: {
        "status": "strong",
        "explanation": "Content Intelligence is Strong.",
        "url": "https://example.com/content",
        "overall_score": 88,
        "overall_band": "Strong",
        "ca_result": {"trends": ["t1"], "scores": {"overall_score": 88}},
    })

    client = TestClient(engine_service.app)
    resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["test_id"] == "00000000-0000-4000-8000-000000000101"
    assert data["test_type"] == "content_intelligence"
    assert data["status"] == "strong"
    assert data["overall_score"] == 88
    assert data["overall_band"] == "Strong"
    assert data["ca_result"]["trends"] == ["t1"]

    assert len(fake_db.run_inserts) == 1
    inserted = fake_db.run_inserts[0]
    assert inserted["test_id"] == "00000000-0000-4000-8000-000000000101"
    assert inserted["user_id"] == "user-2"
    assert inserted["status"] == "strong"
    assert inserted["explanation"] == "Content Intelligence is Strong."
    assert inserted["url"] == "https://example.com/content"
    assert inserted["overall_score"] == 88
    assert inserted["overall_band"] == "Strong"
    assert inserted["ca_result"] == {
        "trends": ["t1"],
        "scores": {"overall_score": 88},
        "delta": {
            "meaningful_change": None,
            "overall_score_delta": None,
            "sufficiency_score_delta": None,
            "freshness_score_delta": None,
            "new_meaningful_trends": [],
        },
    }
    assert fake_db.tests["00000000-0000-4000-8000-000000000101"]["status"] == "strong"
    assert fake_db.tests["00000000-0000-4000-8000-000000000101"]["last_run"] == data["timestamp"]


def test_run_managed_ac_persists_visibility_rollup(monkeypatch, credits_not_enforced):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-3",
        "email": "ac@example.com",
    })

    fake_db = _FakeSupabaseClient([
        {
            "id": "00000000-0000-4000-8000-000000000101",
            "user_id": "user-3",
            "url": "example.com",
            "brand_name": "Example",
            "prompts": ["best example tools", "example alternatives"],
            "ai_platforms": "perplexity",
            "competitors": ["Acme"],
            "test_type": "ai_citations",
        }
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    monkeypatch.setattr(engine_service, "query_citations", lambda **kwargs: {
        # Deliberately stale historical-style summary. The saved run must
        # recompute from raw results before storing rollup fields.
        "summary": {"total_prompts": 5, "mentioned_count": 1, "mention_rate": 20, "errored_count": 0},
        "results": [
            {
                "prompt": "best example tools",
                "response_text": "Example is mentioned.",
                "mentioned": True,
                "citations": ["https://example.com"],
                "body_mentions": {"brand_mentioned": True},
                "citation_mentions": {"domain_mentioned": True},
                "competitor_mentions": {"in_body": [], "in_citations": []},
            },
            {
                "prompt": "example alternatives",
                "response_text": "Acme is mentioned instead.",
                "mentioned": False,
                "citations": [],
                "body_mentions": {"brand_mentioned": False},
                "citation_mentions": {},
                "competitor_mentions": {"in_body": ["Acme"], "in_citations": []},
            },
            {
                "prompt": "provider timeout",
                "response_text": "",
                "mentioned": False,
                "error": "503 Service Unavailable",
                "citations": [],
            },
        ],
        "brand_name": "Example",
        "url": "https://example.com",
        "domain": "example.com",
        "platform": "perplexity",
        "model": "test-model",
    })

    client = TestClient(engine_service.app)
    resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["test_id"] == "00000000-0000-4000-8000-000000000101"
    assert data["test_type"] == "ai_citations"
    assert data["status"] == "completed"
    assert data["overall_score"] == 50
    assert data["overall_band"] == "Good"
    assert data["ca_result"]["summary"]["mention_rate"] == 50
    assert data["ca_result"]["summary"]["total_prompts"] == 2
    assert data["ca_result"]["summary"]["errored_count"] == 1
    assert data["ca_result"]["summary"]["overall_score"] == 50
    assert data["ca_result"]["summary"]["overall_band"] == "Good"

    assert len(fake_db.run_inserts) == 1
    inserted = fake_db.run_inserts[0]
    assert inserted["test_id"] == "00000000-0000-4000-8000-000000000101"
    assert inserted["user_id"] == "user-3"
    assert inserted["overall_score"] == 50
    assert inserted["overall_band"] == "Good"
    assert inserted["ca_result"]["summary"]["mention_rate"] == 50
    assert inserted["ca_result"]["summary"]["overall_score"] == 50
    assert inserted["ca_result"]["summary"]["overall_band"] == "Good"
    assert fake_db.tests["00000000-0000-4000-8000-000000000101"]["status"] == "completed"
    assert fake_db.tests["00000000-0000-4000-8000-000000000101"]["last_run"] == data["timestamp"]


def test_visibility_run_endpoint_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        False,
        raising=False,
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/visibility/runs",
        json={
            "url": "https://example.com",
            "target_entity": "Example",
            "prompts": ["p0"],
            "platforms": ["openai"],
        },
    )

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Visibility action endpoints are disabled"


def test_get_available_credit_units_ignores_expired_and_malformed_grants():
    fake_db = _VisibilityFakeClient(
        credit_grants=[
            {"user_id": "user-1", "remaining_credit_units": "10.00"},
            {
                "user_id": "user-1",
                "remaining_credit_units": "4.00",
                "expires_at": "2026-06-05T00:00:00+00:00",
            },
            {
                "user_id": "user-1",
                "remaining_credit_units": "7.00",
                "expires_at": "2026-06-01T00:00:00+00:00",
            },
            {
                "user_id": "user-1",
                "remaining_credit_units": "3.00",
                "expires_at": "not-a-date",
            },
            {"user_id": "other", "remaining_credit_units": "100.00"},
        ]
    )

    total = engine_service._get_available_credit_units(
        fake_db,
        "user-1",
        now=engine_service.datetime(2026, 6, 4, tzinfo=engine_service.timezone.utc),
    )

    assert str(total) == "14.00"


def test_create_visibility_run_persists_queued_action_run_and_probes(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai", "perplexity"],
        competitors=["Acme", "acme"],
        idempotency_key="idem-1",
    )

    response = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    assert response.status == "queued"
    assert response.estimated_credits == "4.00"
    assert response.reserved_credits == "4.00"
    assert response.probe_count == 4
    assert response.queued_probe_count == 4
    assert response.skipped_probe_count == 0
    assert response.prompt_count == 2
    assert response.platform_count == 2

    decisions = fake_db.tables["action_decisions"]
    runs = fake_db.tables["visibility_runs"]
    probes = fake_db.tables["visibility_probes"]
    usage_events = fake_db.tables["usage_events"]
    credit_ledger = fake_db.tables["credit_ledger"]
    assert len(decisions) == 1
    assert len(runs) == 1
    assert len(probes) == 4
    assert len(usage_events) == 1
    assert len(credit_ledger) == 1
    assert len(fake_db.rpc_calls) == 1
    assert fake_db.rpc_calls[0][0] == "create_visibility_run_queue"

    decision = decisions[0]
    assert decision["allowed"] is True
    assert decision["required_scope"] == "visibility:runs:create"
    assert decision["resource_id"] == response.run_id
    assert decision["reserved_credit_ledger_id"] == "credit-ledger-1"
    assert decision["requested_work"]["probe_count"] == 4

    run = runs[0]
    assert run["id"] == response.run_id
    assert run["action_decision_id"] == response.action_decision_id
    assert run["status"] == "queued"
    assert run["requested_probe_count"] == 4
    assert run["queued_probe_count"] == 4
    assert run["reserved_credits"] == 4.0
    assert run["metadata"]["prompt_count"] == 2
    assert run["metadata"]["platform_count"] == 2

    assert [probe["ordinal"] for probe in probes] == [0, 1, 2, 3]
    assert all(probe["reserved_credits"] == 1.0 for probe in probes)
    assert usage_events[0]["event_type"] == "reservation"
    assert usage_events[0]["status"] == "reserved"
    assert usage_events[0]["credit_units"] == 4.0
    assert credit_ledger[0]["entry_type"] == "reservation"
    assert credit_ledger[0]["credit_units"] == -4.0
    assert credit_ledger[0]["status"] == "pending"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "16.00"


def test_create_visibility_run_canonicalizes_public_platform_aliases(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms=["ChatGPT", "Google Gemini"],
    )

    response = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    probes = fake_db.tables["visibility_probes"]
    assert response.probe_count == 2
    assert [probe["platform"] for probe in probes] == ["openai", "gemini"]
    assert fake_db.tables["visibility_runs"][0]["metadata"]["platform_count"] == 2


def test_visibility_run_endpoint_creates_queued_run_when_enabled(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_URL",
        "https://project.supabase.co",
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {
            "sub": "user-1",
            "email": "user@example.com",
            "role": "authenticated",
        },
    )
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/visibility/runs",
        headers={"Authorization": "Bearer valid-token"},
        json={
            "url": "example.com",
            "target_entity": "Example",
            "prompts": ["p0"],
            "platforms": ["openai", "perplexity"],
            "idempotency_key": "route-idem-1",
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "queued"
    assert data["estimated_credits"] == "2.00"
    assert data["probe_count"] == 2
    assert len(fake_db.rpc_calls) == 1
    assert fake_db.tables["visibility_runs"][0]["id"] == data["run_id"]
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "18.00"
    assert fake_db.tables["credit_ledger"][0]["credit_units"] == -2.0


def test_internal_mcp_visibility_run_create_uses_mcp_actor(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/visibility/runs",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={
            "user_id": "user-1",
            "token_id": "mcp-token-1",
            "url": "example.com",
            "target_entity": "Example",
            "prompts": ["p0"],
            "platforms": ["openai", "perplexity"],
            "idempotency_key": "mcp-idem-1",
        },
    )

    assert resp.status_code == 200
    data = resp.json()["visibility_run"]
    assert data["status"] == "queued"
    assert data["probe_count"] == 2
    run = fake_db.tables["visibility_runs"][0]
    assert run["source"] == "mcp"
    assert run["created_by_actor_type"] == "mcp_token"
    assert run["created_by_actor_id"] == "mcp-token-1"
    assert run["idempotency_key"] == "mcp-idem-1"


def test_visibility_run_list_endpoint_filters_owner_status_and_limit(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_URL",
        "https://project.supabase.co",
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {
            "sub": "user-1",
            "email": "user@example.com",
            "role": "authenticated",
        },
    )
    fake_db = _VisibilityFakeClient(
        visibility_runs=[
            {
                "id": "run-old",
                "user_id": "user-1",
                "status": "completed",
                "source": "api",
                "created_at": "2026-06-04T10:00:00+00:00",
                "url": "https://old.example.com",
                "target_entity": "Old",
                "requested_probe_count": 2,
                "succeeded_probe_count": 2,
                "estimated_credits": "2.00",
                "settled_credits": "2.00",
                "summary": {"mention_rate": 50},
            },
            {
                "id": "run-new",
                "user_id": "user-1",
                "status": "completed",
                "source": "api",
                "created_at": "2026-06-05T10:00:00+00:00",
                "url": "https://new.example.com",
                "target_entity": "New",
                "requested_probe_count": 3,
                "succeeded_probe_count": 3,
                "estimated_credits": "3.00",
                "settled_credits": "3.00",
                "summary": {"mention_rate": 100},
            },
            {
                "id": "run-queued",
                "user_id": "user-1",
                "status": "queued",
                "created_at": "2026-06-06T10:00:00+00:00",
                "url": "https://queued.example.com",
                "target_entity": "Queued",
            },
            {
                "id": "run-other-user",
                "user_id": "user-2",
                "status": "completed",
                "created_at": "2026-06-07T10:00:00+00:00",
                "url": "https://other.example.com",
                "target_entity": "Other",
            },
        ]
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/visibility/runs?status=completed&limit=1",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["limit"] == 1
    assert data["has_more"] is True
    assert data["next_starting_after"] == "run-new"
    assert [run["run_id"] for run in data["runs"]] == ["run-new"]
    assert data["runs"][0]["requested_probe_count"] == 3
    assert data["runs"][0]["summary"]["mention_rate"] == 100
    assert "probes" not in data["runs"][0]
    assert "ca_result" not in data["runs"][0]

    page_two = client.get(
        "/v1/visibility/runs?status=completed&limit=1&starting_after=run-new",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert page_two.status_code == 200
    page_two_data = page_two.json()
    assert page_two_data["has_more"] is False
    assert page_two_data["next_starting_after"] is None
    assert [run["run_id"] for run in page_two_data["runs"]] == ["run-old"]


def test_visibility_run_list_rejects_invalid_cursor(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_URL",
        "https://project.supabase.co",
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {
            "sub": "user-1",
            "email": "user@example.com",
            "role": "authenticated",
        },
    )
    fake_db = _VisibilityFakeClient(visibility_runs=[])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/visibility/runs?starting_after=missing-run",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "invalid_cursor"


def test_visibility_run_status_endpoint_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        False,
        raising=False,
    )

    client = TestClient(engine_service.app)
    resp = client.get("/v1/visibility/runs/run-1")

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Visibility action endpoints are disabled"


def test_visibility_run_status_endpoint_returns_owner_scoped_compact_results(
    monkeypatch,
):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_URL",
        "https://project.supabase.co",
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {
            "sub": "user-1",
            "email": "user@example.com",
            "role": "authenticated",
        },
    )
    fake_db = _VisibilityFakeClient(
        visibility_runs=[
            {
                "id": "00000000-0000-4000-8000-000000000102",
                "user_id": "user-1",
                "action_decision_id": "decision-1",
                "status": "completed",
                "source": "api",
                "created_at": "2026-06-05T10:00:00+00:00",
                "completed_at": "2026-06-05T10:01:00+00:00",
                "url": "https://example.com",
                "target_entity": "Example",
                "language": "en",
                "country": "US",
                "requested_probe_count": 1,
                "queued_probe_count": 0,
                "running_probe_count": 0,
                "succeeded_probe_count": 1,
                "errored_probe_count": 0,
                "cancelled_probe_count": 0,
                "estimated_credits": "1.00",
                "reserved_credits": "1.00",
                "settled_credits": "1.00",
                "summary": {"mention_rate": 100, "attempted_count": 1, "overall_score": None, "overall_band": None},
                "compatibility_ca_result": {
                    "summary": {"mention_rate": 100, "attempted_count": 1, "overall_score": None, "overall_band": None},
                    "results": [{"prompt": "p0", "platform": "openai"}],
                },
            }
        ],
        visibility_probes=[
            {
                "id": "probe-1",
                "user_id": "user-1",
                "run_id": "00000000-0000-4000-8000-000000000102",
                "ordinal": 0,
                "prompt": "p0",
                "platform": "openai",
                "model": "gpt-test",
                "language": "en",
                "country": "US",
                "target_entity": "Example",
                "target_url": "https://example.com",
                "status": "succeeded",
                "attempt_count": 1,
                "reserved_credits": "1.00",
                "settled_credits": "1.00",
            }
        ],
        visibility_probe_results=[
            {
                "user_id": "user-1",
                "run_id": "00000000-0000-4000-8000-000000000102",
                "probe_id": "probe-1",
                "platform": "openai",
                "model": "gpt-test",
                "prompt": "p0",
                "response_text": "Example is mentioned in the answer.",
                "response_excerpt": "Example is mentioned in the answer.",
                "citations": ["https://example.com"],
                "mentioned": True,
                "tokens_used": 11,
                "latency_ms": 700,
            }
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get(
        "/v1/visibility/runs/00000000-0000-4000-8000-000000000102?include_probes=true&include_results=true",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["run_id"] == "00000000-0000-4000-8000-000000000102"
    assert data["status"] == "completed"
    assert data["requested_probe_count"] == 1
    assert data["settled_credits"] == "1.00"
    assert data["summary"]["mention_rate"] == 100
    assert data["summary"]["overall_score"] == 100
    assert data["summary"]["overall_band"] == "Strong"
    assert data["ca_result"]["summary"]["mention_rate"] == 100
    assert data["ca_result"]["summary"]["overall_score"] == 100
    assert data["ca_result"]["summary"]["overall_band"] == "Strong"
    assert len(data["probes"]) == 1
    assert data["probes"][0]["id"] == "probe-1"
    assert data["probes"][0]["result"]["mentioned"] is True
    assert data["probes"][0]["result"]["citation_count"] == 1


def test_visibility_run_status_builds_ca_result_from_probe_metadata_when_unstored():
    fake_db = _VisibilityFakeClient(
        visibility_runs=[
            {
                "id": "run-1",
                "user_id": "user-1",
                "status": "completed",
                "created_at": "2026-06-05T10:00:00+00:00",
                "completed_at": "2026-06-05T10:01:00+00:00",
                "url": "https://example.com",
                "target_entity": "Example",
                "language": "en",
                "country": "US",
                "requested_probe_count": 1,
                "succeeded_probe_count": 1,
                "settled_credits": "1.00",
            }
        ],
        visibility_probes=[
            {
                "id": "probe-1",
                "user_id": "user-1",
                "run_id": "run-1",
                "ordinal": 0,
                "prompt": "best ai visibility tools",
                "platform": "openai",
                "model": "gpt-test",
                "target_entity": "Example",
                "target_url": "https://example.com",
                "status": "succeeded",
            }
        ],
        visibility_probe_results=[
            {
                "user_id": "user-1",
                "run_id": "run-1",
                "probe_id": "probe-1",
                "response_text": "Example is mentioned in the answer.",
                "citations": ["https://example.com"],
                "mentioned": True,
                "tokens_used": 11,
                "latency_ms": 700,
            }
        ],
    )

    response = engine_service._get_visibility_run_status_for_user(
        fake_db,
        user_id="user-1",
        run_id="run-1",
        include_results=True,
    )

    assert response.ca_result is not None
    result = response.ca_result["results"][0]
    assert result["prompt"] == "best ai visibility tools"
    assert result["platform"] == "openai"
    assert result["model"] == "gpt-test"
    assert (
        response.ca_result["platform_results"]["openai"]["summary"]["mention_rate"]
        == 100
    )
    assert response.ca_result["summary"]["overall_score"] == 100
    assert response.ca_result["summary"]["overall_band"] == "Strong"


def test_visibility_run_status_returns_404_for_other_user(monkeypatch):
    fake_db = _VisibilityFakeClient(
        visibility_runs=[
            {
                "id": "run-1",
                "user_id": "user-2",
                "status": "queued",
                "url": "https://example.com",
                "target_entity": "Example",
            }
        ]
    )

    try:
        engine_service._get_visibility_run_status_for_user(
            fake_db,
            user_id="user-1",
            run_id="run-1",
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("Expected non-owned visibility run to be hidden")


def test_visibility_run_status_maps_postgrest_no_rows_to_404():
    class _NotFoundQuery:
        def select(self, _fields):
            return self

        def eq(self, _key, _value):
            return self

        def single(self):
            return self

        def execute(self):
            raise RuntimeError("PGRST116: JSON object requested, multiple (or no) rows returned")

    class _NotFoundClient:
        def table(self, _name):
            return _NotFoundQuery()

    with pytest.raises(engine_service.HTTPException) as exc_info:
        engine_service._get_visibility_run_status_for_user(
            _NotFoundClient(),
            user_id="user-1",
            run_id="fabricated-run-id",
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Visibility run not found"


def test_v1_responses_are_not_cacheable():
    client = TestClient(engine_service.app)

    response = client.get("/v1/usage?recent_limit=1")

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"


_CANCEL_RUN_ID = "9df3b562-0d3b-4b5e-9d3a-3a9d1c2b4f60"


class _CancelRpcClient:
    """Minimal fake supabase client for the cancel_visibility_run RPC path."""

    def __init__(self, data):
        self._data = data
        self.calls = []

    def rpc(self, fn_name, params):
        self.calls.append((fn_name, params))
        data = self._data

        class _Result:
            def execute(self):
                class _Resp:
                    pass

                resp = _Resp()
                resp.data = data
                return resp

        return _Result()


def _cancel_rpc_payload(**overrides):
    """RPC payload for a cancel that terminated the run (nothing in flight)."""

    payload = {
        "run_id": _CANCEL_RUN_ID,
        "run_status": "partially_completed",
        "already_terminal": False,
        "newly_cancelled_count": 31,
        "newly_cancelled_reserved_credits": 372.0,
        "queued_probe_count": 0,
        "running_probe_count": 0,
        "succeeded_probe_count": 19,
        "errored_probe_count": 0,
        "cancelled_probe_count": 31,
        "run_settled_credits": 228.0,
        "released_credits": 372.0,
        "billing_pending": False,
    }
    payload.update(overrides)
    return payload


def test_cancel_visibility_run_endpoint_maps_refund_and_forwards_owner(monkeypatch):
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a: None)
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service, "ENABLE_VISIBILITY_ACTION_ENDPOINTS", True, raising=False
    )
    monkeypatch.setattr(
        engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False
    )
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {
            "sub": "user-1",
            "email": "user@example.com",
            "role": "authenticated",
        },
    )
    fake_db = _CancelRpcClient(_cancel_rpc_payload())
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post(
        f"/v1/visibility/runs/{_CANCEL_RUN_ID}/cancel",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["run_id"] == _CANCEL_RUN_ID
    assert data["status"] == "partially_completed"
    assert data["already_terminal"] is False
    assert data["cancelled_now"] == 31
    assert data["cancelled_probe_count"] == 31
    assert data["succeeded_probe_count"] == 19
    assert data["settled_credits"] == "228.00"
    assert data["released_credits"] == "372.00"
    assert data["billing_pending"] is False
    assert fake_db.calls == [
        (
            "cancel_visibility_run",
            {"p_run_id": _CANCEL_RUN_ID, "p_user_id": "user-1"},
        )
    ]


def test_cancel_visibility_run_drain_reports_billing_pending():
    fake_db = _CancelRpcClient(
        _cancel_rpc_payload(
            run_status="running",
            newly_cancelled_count=28,
            queued_probe_count=0,
            running_probe_count=3,
            cancelled_probe_count=28,
            run_settled_credits=228.0,
            released_credits=0,
            billing_pending=True,
        )
    )

    response = engine_service._cancel_visibility_run_for_user(
        fake_db, user_id="user-1", run_id=_CANCEL_RUN_ID
    )

    assert response.status == "running"
    assert response.cancelled_now == 28
    assert response.running_probe_count == 3
    assert response.released_credits == "0.00"
    assert response.billing_pending is True


def test_cancel_visibility_run_maps_not_found_and_forwards_owner():
    fake_db = _CancelRpcClient({"not_found": True})

    try:
        engine_service._cancel_visibility_run_for_user(
            fake_db, user_id="user-1", run_id=_CANCEL_RUN_ID
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("Expected non-owned visibility run cancel to be hidden")
    assert fake_db.calls == [("cancel_visibility_run", {"p_run_id": _CANCEL_RUN_ID, "p_user_id": "user-1"})]


def test_cancel_visibility_run_maps_already_terminal_response():
    fake_db = _CancelRpcClient(
        _cancel_rpc_payload(
            run_status="partially_completed",
            already_terminal=True,
            newly_cancelled_count=0,
            released_credits=0,
        )
    )

    response = engine_service._cancel_visibility_run_for_user(
        fake_db, user_id="user-1", run_id=_CANCEL_RUN_ID
    )

    assert response.already_terminal is True
    assert response.cancelled_now == 0
    assert response.status == "partially_completed"


def test_visibility_run_request_normalizes_blank_idempotency_key():
    """Blank keys must become None: clients (the shipped CLI) send "" when no
    key was given, and storing "" collides on the unique
    (user_id, source, idempotency_key) index for every later keyless create.
    """

    for blank in ("", "   ", None):
        body = engine_service.VisibilityRunCreateRequest(
            url="https://example.com",
            target_entity="Example",
            prompts=["p0"],
            platforms=["perplexity"],
            idempotency_key=blank,
        )
        request = engine_service._visibility_run_request_from_body(body, "https://example.com")
        assert request.idempotency_key is None

    body = engine_service.VisibilityRunCreateRequest(
        url="https://example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms=["perplexity"],
        idempotency_key="  real-key  ",
    )
    assert engine_service._visibility_run_request_from_body(body, "https://example.com").idempotency_key == "real-key"


def test_cancel_visibility_run_rejects_non_uuid_run_id():
    fake_db = _CancelRpcClient(_cancel_rpc_payload())

    try:
        engine_service._cancel_visibility_run_for_user(
            fake_db, user_id="user-1", run_id="not-a-uuid"
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("Expected non-UUID run id to 404")
    assert fake_db.calls == []


def test_cancel_visibility_run_endpoint_enforces_suspension(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service, "ENABLE_VISIBILITY_ACTION_ENDPOINTS", True, raising=False
    )
    monkeypatch.setattr(
        engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False
    )
    monkeypatch.setattr(
        engine_service,
        "_validate_supabase_jwt",
        lambda token: {
            "sub": "user-1",
            "email": "user@example.com",
            "role": "authenticated",
        },
    )
    fake_db = _CancelRpcClient(_cancel_rpc_payload())
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    suspension_checks = []

    def _record_suspension_check(client, user_id, request=None):
        suspension_checks.append(user_id)
        raise engine_service.HTTPException(status_code=403, detail="Account suspended")

    monkeypatch.setattr(
        engine_service, "_enforce_profile_not_suspended", _record_suspension_check
    )

    client = TestClient(engine_service.app)
    resp = client.post(
        f"/v1/visibility/runs/{_CANCEL_RUN_ID}/cancel",
        headers={"Authorization": "Bearer valid-token"},
    )

    assert resp.status_code == 403
    assert suspension_checks == ["user-1"]
    assert fake_db.calls == []


def test_cancel_visibility_run_endpoint_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "ENABLE_VISIBILITY_ACTION_ENDPOINTS",
        False,
        raising=False,
    )

    client = TestClient(engine_service.app)
    resp = client.post(f"/v1/visibility/runs/{_CANCEL_RUN_ID}/cancel")

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Visibility action endpoints are disabled"


def test_internal_mcp_cancel_visibility_run_requires_secret(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service, "ENABLE_VISIBILITY_ACTION_ENDPOINTS", True, raising=False
    )
    monkeypatch.setattr(
        engine_service, "_enforce_profile_not_suspended", lambda *a, **kw: None
    )
    fake_db = _CancelRpcClient(_cancel_rpc_payload())
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)

    denied = client.post(
        f"/v1/internal/mcp/visibility/runs/{_CANCEL_RUN_ID}/cancel",
        json={"user_id": "user-1", "token_id": "token-1"},
    )
    assert denied.status_code == 401

    resp = client.post(
        f"/v1/internal/mcp/visibility/runs/{_CANCEL_RUN_ID}/cancel",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "token-1"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["cancelled_now"] == 31
    assert data["released_credits"] == "372.00"
    assert fake_db.calls[-1] == (
        "cancel_visibility_run",
        {"p_run_id": _CANCEL_RUN_ID, "p_user_id": "user-1"},
    )


def test_create_visibility_run_reserves_across_multiple_credit_grants(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[
            {"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "1.50"},
            {"id": "grant-b", "user_id": "user-1", "remaining_credit_units": "3.00"},
        ]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai", "perplexity"],
    )

    response = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    assert response.estimated_credits == "4.00"
    assert response.reserved_credits == "4.00"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "0.00"
    assert fake_db.tables["credit_grants"][1]["remaining_credit_units"] == "0.50"
    assert fake_db.tables["credit_ledger"][0]["metadata"]["grants"] == [
        {"grant_id": "grant-a", "credit_units": "1.50"},
        {"grant_id": "grant-b", "credit_units": "2.50"},
    ]


def test_create_visibility_run_supports_uneven_explicit_probes(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        probes=[
            engine_service.VisibilityProbeInput(prompt="p0", platform="openai"),
            engine_service.VisibilityProbeInput(prompt="p1", platform="openai"),
            engine_service.VisibilityProbeInput(prompt="p2", platform="perplexity"),
        ],
        language="ET",
        country="ee",
    )

    response = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    probes = fake_db.tables["visibility_probes"]
    assert response.probe_count == 3
    assert response.prompt_count == 3
    assert response.platform_count == 2
    assert [(probe["prompt"], probe["platform"]) for probe in probes] == [
        ("p0", "openai"),
        ("p1", "openai"),
        ("p2", "perplexity"),
    ]
    assert all(probe["language"] == "et" for probe in probes)
    assert all(probe["country"] == "EE" for probe in probes)


def test_create_visibility_run_partially_queues_until_credits_are_exhausted(
    monkeypatch,
):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "1.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai", "perplexity"],
    )

    response = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    decisions = fake_db.tables["action_decisions"]
    runs = fake_db.tables["visibility_runs"]
    probes = fake_db.tables["visibility_probes"]
    usage_events = fake_db.tables["usage_events"]
    credit_ledger = fake_db.tables["credit_ledger"]
    assert len(decisions) == 1
    assert response.status == "partially_queued"
    assert response.estimated_credits == "4.00"
    assert response.reserved_credits == "1.00"
    assert response.probe_count == 4
    assert response.queued_probe_count == 1
    assert response.skipped_probe_count == 3
    assert response.skipped_reason == "insufficient_credits"
    assert decisions[0]["allowed"] is True
    assert decisions[0]["reason"] == "partial_insufficient_credits"
    assert decisions[0]["metadata"]["reserved_credits"] == 1.0
    assert decisions[0]["metadata"]["skipped_probe_count"] == 3
    assert len(runs) == 1
    assert runs[0]["requested_probe_count"] == 4
    assert runs[0]["queued_probe_count"] == 1
    assert runs[0]["cancelled_probe_count"] == 3
    assert runs[0]["estimated_credits"] == 4.0
    assert runs[0]["reserved_credits"] == 1.0
    assert [probe["status"] for probe in probes] == ["queued", "cancelled", "cancelled", "cancelled"]
    assert [probe["reserved_credits"] for probe in probes] == [1.0, 0.0, 0.0, 0.0]
    assert all(
        probe.get("error_code") == "insufficient_credits"
        for probe in probes
        if probe["status"] == "cancelled"
    )
    assert usage_events[0]["credit_units"] == 1.0
    assert usage_events[0]["probe_count"] == 1
    assert credit_ledger[0]["credit_units"] == -1.0
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "0.00"


def test_create_visibility_run_denies_when_no_credits_can_be_reserved(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "0.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai", "perplexity"],
    )

    try:
        engine_service._create_visibility_run_for_user(
            fake_db,
            {"user_id": "user-1", "email": "user@example.com"},
            body,
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 402
        assert exc.detail["reason"] == "insufficient_credits"
        assert exc.detail["estimated_credits"] == "4.00"
    else:
        raise AssertionError("Expected zero-credit denial")

    decisions = fake_db.tables["action_decisions"]
    assert len(decisions) == 1
    assert decisions[0]["allowed"] is False
    assert decisions[0]["reason"] == "insufficient_credits"
    assert fake_db.tables["visibility_runs"] == []
    assert fake_db.tables["visibility_probes"] == []
    assert fake_db.tables["credit_ledger"] == []
    assert fake_db.rpc_calls == []


def test_create_visibility_run_rejects_unsafe_url_before_credit_or_queue(
    monkeypatch,
):
    def reject_url(_url):
        raise engine_service.HTTPException(status_code=400, detail="Unsafe target URL")

    monkeypatch.setattr(engine_service, "_normalize_url", reject_url)
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="http://127.0.0.1:8000/admin",
        target_entity="Example",
        prompts=["p0"],
        platforms=["openai"],
    )

    try:
        engine_service._create_visibility_run_for_user(
            fake_db,
            {"user_id": "user-1", "email": "user@example.com"},
            body,
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 400
        assert exc.detail == "Unsafe target URL"
    else:
        raise AssertionError("Expected unsafe URL rejection")

    assert fake_db.tables["security_events"][0]["event_type"] == "unsafe_url_rejected"
    assert fake_db.tables["security_events"][0]["metadata"]["endpoint"] == "visibility_runs_create"
    assert fake_db.tables["action_decisions"] == []
    assert fake_db.tables["visibility_runs"] == []
    assert fake_db.tables["visibility_probes"] == []
    assert fake_db.tables["usage_events"] == []
    assert fake_db.tables["credit_ledger"] == []
    assert fake_db.rpc_calls == []


def test_create_visibility_run_rejects_unsupported_platform_before_queue(
    monkeypatch,
):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms=["unknown-ai"],
    )

    try:
        engine_service._create_visibility_run_for_user(
            fake_db,
            {"user_id": "user-1", "email": "user@example.com"},
            body,
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 400
        assert exc.detail["reason"] == "invalid_request"
        assert exc.detail["errors"] == ["unsupported_platform"]
    else:
        raise AssertionError("Expected unsupported platform rejection")

    decisions = fake_db.tables["action_decisions"]
    assert len(decisions) == 1
    assert decisions[0]["allowed"] is False
    assert decisions[0]["reason"] == "invalid_request"
    assert decisions[0]["requested_work"]["probe_count"] == 0
    assert fake_db.tables["visibility_runs"] == []
    assert fake_db.tables["visibility_probes"] == []
    assert fake_db.tables["credit_ledger"] == []
    assert fake_db.rpc_calls == []


def test_create_visibility_run_rejects_excessive_probe_count_before_queue(
    monkeypatch,
):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "500.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        probes=[
            engine_service.VisibilityProbeInput(prompt="p0", platform="openai")
            for _idx in range(401)
        ],
    )

    try:
        engine_service._create_visibility_run_for_user(
            fake_db,
            {"user_id": "user-1", "email": "user@example.com"},
            body,
        )
    except engine_service.HTTPException as exc:
        assert exc.status_code == 400
        assert exc.detail["reason"] == "invalid_request"
        assert exc.detail["errors"] == ["too_many_probes"]
    else:
        raise AssertionError("Expected excessive probe count rejection")

    decisions = fake_db.tables["action_decisions"]
    assert len(decisions) == 1
    assert decisions[0]["allowed"] is False
    assert decisions[0]["reason"] == "invalid_request"
    assert decisions[0]["requested_work"]["probe_count"] == 401
    assert fake_db.tables["visibility_runs"] == []
    assert fake_db.tables["visibility_probes"] == []
    assert fake_db.tables["credit_ledger"] == []
    assert fake_db.rpc_calls == []


def test_create_visibility_run_returns_existing_idempotent_run(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        visibility_runs=[
            {
                "id": "run-existing",
                "user_id": "user-1",
                "source": "api",
                "idempotency_key": "idem-existing",
                "action_decision_id": "decision-existing",
                "status": "queued",
                "estimated_credits": "2.00",
                "requested_probe_count": 2,
                "metadata": {"prompt_count": 1, "platform_count": 2},
            }
        ]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms=["openai", "perplexity"],
        idempotency_key="idem-existing",
    )

    response = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    assert response.run_id == "run-existing"
    assert response.action_decision_id == "decision-existing"
    assert response.estimated_credits == "2.00"
    assert response.probe_count == 2
    assert fake_db.tables["action_decisions"] == []
    assert fake_db.tables["visibility_probes"] == []
    assert fake_db.rpc_calls == []


def test_execute_visibility_probe_maps_successful_provider_result(monkeypatch):
    captured = {}

    def fake_query_citations(**kwargs):
        captured.update(kwargs)
        return {
            "results": [
                {
                    "prompt": "best enterprise ai seo tools",
                    "platform": "openai",
                    "response_text": "Acme Outdoor is mentioned as an outdoor gear shop.",
                    "citations": ["https://www.acme-outdoor.example/"],
                    "body_mentions": {
                        "brand_mentioned": True,
                        "url_mentioned": False,
                        "domain_mentioned": False,
                    },
                    "citation_mentions": {
                        "brand_mentioned": False,
                        "url_mentioned": True,
                        "domain_mentioned": True,
                    },
                    "competitor_mentions": {"mentioned": ["Elmo"], "in_body": ["Elmo"]},
                    "mentioned": True,
                    "tokens_used": 42,
                    "elapsed_seconds": 1.25,
                    "provider_metadata": {
                        "provider": "google",
                        "grounding": {"web_search_query_count": 1},
                    },
                    "error": None,
                }
            ],
            "summary": {"attempted_count": 1, "mentioned_count": 1},
            "brand_name": "Acme Outdoor",
            "url": "https://www.acme-outdoor.example",
            "model": "gpt-test",
            "platform": "openai",
            "total_tokens": 42,
            "elapsed_seconds": 1.3,
            "analysis_date": "2026-06-04T12:00:00+00:00",
            "error": None,
        }

    monkeypatch.setattr(engine_service, "query_citations", fake_query_citations)

    execution = engine_service._execute_visibility_probe(
        {
            "id": "probe-1",
            "run_id": "run-1",
            "user_id": "user-1",
            "prompt": "best enterprise ai seo tools",
            "platform": "openai",
            "target_entity": "Acme Outdoor",
            "target_url": "https://www.acme-outdoor.example",
            "competitors": ["Elmo"],
            "language": "et",
            "country": "EE",
        }
    )

    assert captured == {
        "prompts": ["best enterprise ai seo tools"],
        "brand_name": "Acme Outdoor",
        "url": "https://www.acme-outdoor.example",
        "platform": "openai",
        "competitors": ["Elmo"],
        "language": "et",
        "country": "EE",
        "models": None,
    }
    assert execution["status"] == "succeeded"
    result = execution["result"]
    assert result["probe_id"] == "probe-1"
    assert result["run_id"] == "run-1"
    assert result["platform"] == "openai"
    assert result["model"] == "gpt-test"
    assert result["mentioned"] is True
    assert result["citations"] == ["https://www.acme-outdoor.example/"]
    assert result["latency_ms"] == 1250
    assert result["tokens_used"] == 42
    assert result["error_code"] is None
    assert result["provider_metadata"]["summary"]["mentioned_count"] == 1
    assert result["provider_metadata"]["provider_response"] == {
        "provider": "google",
        "grounding": {"web_search_query_count": 1},
    }


def test_execute_visibility_probe_maps_provider_error(monkeypatch):
    monkeypatch.setattr(
        engine_service,
        "query_citations",
        lambda **kwargs: {
            "results": [],
            "platform": "grok",
            "error": "Missing XAI_API_KEY",
        },
    )

    execution = engine_service._execute_visibility_probe(
        {
            "id": "probe-1",
            "run_id": "run-1",
            "user_id": "user-1",
            "prompt": "best enterprise ai seo tools",
            "platform": "grok",
            "target_entity": "Acme Outdoor",
            "target_url": "https://www.acme-outdoor.example",
        }
    )

    assert execution["status"] == "errored"
    result = execution["result"]
    assert result["error_code"] == "provider_error"
    assert result["error_message"] == "Missing XAI_API_KEY"
    assert result["response_text"] == ""
    assert result["citations"] == []


def test_execute_visibility_probe_rejects_invalid_probe_without_provider_call(
    monkeypatch,
):
    def fail_query_citations(**kwargs):
        raise AssertionError("provider should not be called")

    monkeypatch.setattr(engine_service, "query_citations", fail_query_citations)

    execution = engine_service._execute_visibility_probe(
        {
            "id": "probe-1",
            "run_id": "run-1",
            "user_id": "user-1",
            "prompt": "best enterprise ai seo tools",
            "platform": "openai",
        }
    )

    assert execution["status"] == "errored"
    assert execution["result"]["error_code"] == "probe_invalid"
    assert "target_entity" in execution["result"]["error_message"]
    assert "target_url" in execution["result"]["error_message"]


def test_visibility_probe_execution_billing_policy():
    probe = {"reserved_credits": "1.00"}

    assert (
        engine_service._visibility_probe_execution_settled_credits(
            probe,
            {
                "status": "succeeded",
                "result": {"response_text": "Useful answer"},
            },
        )
        == Decimal("1.00")
    )
    assert (
        engine_service._visibility_probe_execution_settled_credits(
            probe,
            {
                "status": "errored",
                "result": {"response_text": "Partial answer", "error_code": "provider_error"},
            },
        )
        == Decimal("1.00")
    )
    assert (
        engine_service._visibility_probe_execution_settled_credits(
            probe,
            {
                "status": "errored",
                "result": {"response_text": "", "citations": [], "error_code": "provider_error"},
            },
        )
        == Decimal("0.00")
    )
    assert (
        engine_service._visibility_probe_execution_settled_credits(
            probe,
            {
                "status": "timed_out",
                "result": {"response_text": ""},
            },
        )
        == Decimal("0.00")
    )


def test_complete_visibility_probe_rolls_up_run_and_settles_reservation(
    monkeypatch,
):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[
            {"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "20.00"}
        ]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai"],
    )
    created = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )
    probes = fake_db.tables["visibility_probes"]
    assert created.probe_count == 2

    probes[0].update(
        {
            "status": "running",
            "worker_id": "worker-1",
            "lease_expires_at": "future",
        }
    )
    first_completion = engine_service._complete_visibility_probe(
        fake_db,
        {
            "probe_id": probes[0]["id"],
            "run_id": created.run_id,
            "user_id": "user-1",
            "status": "succeeded",
            "result": {
                "platform": "openai",
                "model": "gpt-test",
                "prompt": "p0",
                "response_text": "Example appears in the answer.",
                "response_excerpt": "Example appears in the answer.",
                "citations": ["https://example.com"],
                "body_mentions": {"brand_mentioned": True},
                "citation_mentions": {"domain_mentioned": True},
                "competitor_mentions": {},
                "mentioned": True,
                "tokens_used": 12,
                "latency_ms": 900,
                "provider_metadata": {"source": "test"},
            },
        },
        worker_id="worker-1",
        settled_credits=Decimal("1.00"),
    )

    assert fake_db.rpc_calls[-1][0] == "complete_visibility_probe"
    assert first_completion["run_status"] == "running"
    assert first_completion["remaining_probe_count"] == 1
    run = fake_db.tables["visibility_runs"][0]
    assert run["status"] == "running"
    assert run["queued_probe_count"] == 1
    assert run["running_probe_count"] == 0
    assert run["succeeded_probe_count"] == 1
    assert run["settled_credits"] == 1.0
    assert fake_db.tables["visibility_probe_results"][0]["mentioned"] is True
    assert fake_db.tables["credit_ledger"][0]["status"] == "pending"
    assert fake_db.tables["usage_events"][0]["status"] == "reserved"

    probes[1].update(
        {
            "status": "running",
            "worker_id": "worker-1",
            "lease_expires_at": "future",
        }
    )
    second_completion = engine_service._complete_visibility_probe(
        fake_db,
        {
            "probe_id": probes[1]["id"],
            "run_id": created.run_id,
            "user_id": "user-1",
            "status": "errored",
            "result": {
                "platform": "openai",
                "prompt": "p1",
                "response_text": "",
                "response_excerpt": "",
                "citations": [],
                "mentioned": False,
                "tokens_used": 0,
                "error_code": "provider_error",
                "error_message": "temporary provider failure",
            },
        },
        worker_id="worker-1",
        settled_credits=Decimal("0.00"),
    )

    assert second_completion["run_status"] == "partially_completed"
    assert second_completion["remaining_probe_count"] == 0
    assert run["status"] == "partially_completed"
    assert run["succeeded_probe_count"] == 1
    assert run["errored_probe_count"] == 1
    assert run["settled_credits"] == 1.0
    assert fake_db.tables["credit_ledger"][0]["status"] == "settled"
    assert fake_db.tables["credit_ledger"][0]["metadata"]["released_credits"] == 1.0
    assert fake_db.tables["usage_events"][0]["status"] == "settled"
    assert fake_db.tables["usage_events"][0]["metadata"]["released_credits"] == 1.0
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "19.00"
    assert len(fake_db.tables["visibility_probe_results"]) == 2


def test_complete_visibility_probe_rejects_invalid_status():
    fake_db = _VisibilityFakeClient()

    try:
        engine_service._complete_visibility_probe(
            fake_db,
            {"probe_id": "probe-1", "status": "invalid", "result": {}},
            worker_id="worker-1",
        )
    except ValueError as exc:
        assert "invalid visibility probe completion status" in str(exc)
    else:
        raise AssertionError("Expected invalid status to be rejected")


def test_process_visibility_probe_batch_claims_executes_and_completes(
    monkeypatch,
):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai"],
        competitors=["Acme"],
    )
    created = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )
    provider_calls = []

    def fake_query_citations(**kwargs):
        provider_calls.append(kwargs)
        prompt = kwargs["prompts"][0]
        return {
            "results": [
                {
                    "prompt": prompt,
                    "platform": "openai",
                    "response_text": f"Answer for {prompt} mentions Example.",
                    "citations": ["https://example.com"],
                    "body_mentions": {"brand_mentioned": True},
                    "citation_mentions": {"domain_mentioned": True},
                    "competitor_mentions": {"mentioned": ["Acme"]},
                    "mentioned": True,
                    "tokens_used": 10,
                    "elapsed_seconds": 0.5,
                    "error": None,
                }
            ],
            "summary": {"attempted_count": 1, "mentioned_count": 1},
            "model": "gpt-test",
            "platform": "openai",
            "total_tokens": 10,
            "elapsed_seconds": 0.5,
            "error": None,
        }

    monkeypatch.setattr(engine_service, "query_citations", fake_query_citations)

    summary = engine_service._process_visibility_probe_batch(
        fake_db,
        worker_id="worker-1",
        platform="openai",
        limit=5,
    )

    assert summary["claimed_count"] == 2
    assert summary["completed_count"] == 2
    assert summary["errored_count"] == 0
    assert summary["completion_error_count"] == 0
    assert summary["compatibility_error_count"] == 0
    assert summary["refreshed_run_ids"] == [created.run_id]
    assert [call["prompts"][0] for call in provider_calls] == ["p0", "p1"]
    assert all(call["competitors"] == ["Acme"] for call in provider_calls)
    assert [name for name, _params in fake_db.rpc_calls] == [
        "create_visibility_run_queue",
        "expire_exhausted_visibility_probes",
        "claim_visibility_probes",
        "complete_visibility_probe",
        "complete_visibility_probe",
    ]
    completions = [params for name, params in fake_db.rpc_calls if name == "complete_visibility_probe"]
    assert [params["p_settled_credits"] for params in completions] == [1.0, 1.0]
    run = fake_db.tables["visibility_runs"][0]
    assert run["status"] == "completed"
    assert run["queued_probe_count"] == 0
    assert run["running_probe_count"] == 0
    assert run["succeeded_probe_count"] == 2
    assert run["settled_credits"] == 2.0
    assert run["compatibility_ca_result"]["summary"]["mention_rate"] == 100
    assert run["compatibility_ca_result"]["platform"] == "openai"
    assert run["summary"]["attempted_count"] == 2
    assert fake_db.tables["credit_ledger"][0]["status"] == "settled"
    assert fake_db.tables["usage_events"][0]["status"] == "settled"
    assert len(fake_db.tables["visibility_probe_results"]) == 2


def test_extend_visibility_probe_leases_updates_only_owned_running_probes():
    class _Recorder:
        def __init__(self):
            self.table_name = None
            self.payload = None
            self.filters = []
            self.executed = False

        def table(self, name):
            self.table_name = name
            return self

        def update(self, payload):
            self.payload = payload
            return self

        def in_(self, col, vals):
            self.filters.append(("in", col, list(vals)))
            return self

        def eq(self, col, val):
            self.filters.append(("eq", col, val))
            return self

        def execute(self):
            self.executed = True
            return None

    rec = _Recorder()
    engine_service._extend_visibility_probe_leases(
        rec, ["p1", "p2"], worker_id="w-1", lease_seconds=120,
    )

    assert rec.table_name == "visibility_probes"
    assert list(rec.payload.keys()) == ["lease_expires_at"]
    assert ("in", "id", ["p1", "p2"]) in rec.filters
    assert ("eq", "worker_id", "w-1") in rec.filters
    assert ("eq", "status", "running") in rec.filters
    assert rec.executed is True


def test_extend_visibility_probe_leases_skips_when_no_ids():
    class _BoomClient:
        def table(self, *a, **k):
            raise AssertionError("must not touch the DB when there are no probe ids")

    # Filters out None/empty and returns without touching the DB.
    engine_service._extend_visibility_probe_leases(
        _BoomClient(), [None, ""], worker_id="w-1", lease_seconds=120,
    )


def test_extend_visibility_probe_leases_swallows_db_errors():
    class _BoomOnExecute:
        def table(self, *a, **k):
            return self

        def update(self, *a, **k):
            return self

        def in_(self, *a, **k):
            return self

        def eq(self, *a, **k):
            return self

        def execute(self):
            raise RuntimeError("db unavailable")

    # A failed renewal is best-effort and must not raise into the batch loop.
    engine_service._extend_visibility_probe_leases(
        _BoomOnExecute(), ["p1"], worker_id="w-1", lease_seconds=60,
    )


def test_process_visibility_probe_batch_renews_lease_during_slow_batch(monkeypatch):
    """When batch processing outlasts the renewal interval, the lease on the
    claimed probes must be heartbeated so the tail can't expire and be
    re-claimed + re-executed (duplicate paid provider calls) by another worker."""
    import datetime as _dt

    monkeypatch.setattr(engine_service, "_normalize_url", lambda url: "https://example.com")
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"user_id": "user-1", "remaining_credit_units": "20.00"}]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0", "p1"],
        platforms=["openai"],
    )
    engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    # A mutable clock advanced once per provider call, so the second probe is
    # processed well past the renewal interval regardless of other now() calls.
    clock = {"t": _dt.datetime(2026, 7, 4, 12, 0, 0, tzinfo=_dt.timezone.utc)}

    def fake_query_citations(**kwargs):
        clock["t"] = clock["t"] + _dt.timedelta(seconds=10_000)
        prompt = kwargs["prompts"][0]
        return {
            "results": [
                {
                    "prompt": prompt,
                    "platform": "openai",
                    "response_text": f"Answer for {prompt} mentions Example.",
                    "citations": ["https://example.com"],
                    "body_mentions": {"brand_mentioned": True},
                    "citation_mentions": {"domain_mentioned": True},
                    "competitor_mentions": {"mentioned": []},
                    "mentioned": True,
                    "tokens_used": 10,
                    "elapsed_seconds": 0.5,
                    "error": None,
                }
            ],
            "summary": {"attempted_count": 1, "mentioned_count": 1},
            "model": "gpt-test",
            "platform": "openai",
            "total_tokens": 10,
            "elapsed_seconds": 0.5,
            "error": None,
        }

    monkeypatch.setattr(engine_service, "query_citations", fake_query_citations)

    class _FakeDatetime(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock["t"]

    monkeypatch.setattr(engine_service, "datetime", _FakeDatetime)

    renew_calls = []

    def spy_extend(client, ids, *, worker_id, lease_seconds):
        renew_calls.append((list(ids), worker_id, lease_seconds))

    monkeypatch.setattr(engine_service, "_extend_visibility_probe_leases", spy_extend)

    summary = engine_service._process_visibility_probe_batch(
        fake_db,
        worker_id="worker-1",
        platform="openai",
        limit=5,
        lease_seconds=60,
    )

    assert summary["claimed_count"] == 2
    assert len(renew_calls) == 1
    ids, worker_id, lease_seconds = renew_calls[0]
    assert worker_id.startswith("worker-1:")
    assert lease_seconds == 60
    assert len(ids) == 2


def test_process_visibility_probe_batch_releases_empty_provider_failures(
    monkeypatch,
):
    monkeypatch.setattr(
        engine_service,
        "_normalize_url",
        lambda url: "https://example.com",
    )
    fake_db = _VisibilityFakeClient(
        credit_grants=[
            {"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "20.00"}
        ]
    )
    body = engine_service.VisibilityRunCreateRequest(
        url="example.com",
        target_entity="Example",
        prompts=["p0"],
        platforms=["openai"],
    )
    created = engine_service._create_visibility_run_for_user(
        fake_db,
        {"user_id": "user-1", "email": "user@example.com"},
        body,
    )

    monkeypatch.setattr(
        engine_service,
        "query_citations",
        lambda **kwargs: {
            "results": [],
            "platform": "openai",
            "error": "provider unavailable",
        },
    )

    summary = engine_service._process_visibility_probe_batch(
        fake_db,
        worker_id="worker-1",
        platform="openai",
        limit=5,
    )

    assert summary["claimed_count"] == 1
    assert summary["completed_count"] == 1
    assert summary["errored_count"] == 1
    assert summary["refreshed_run_ids"] == [created.run_id]
    assert fake_db.rpc_calls[-1][0] == "complete_visibility_probe"
    assert fake_db.rpc_calls[-1][1]["p_settled_credits"] == 0.0
    run = fake_db.tables["visibility_runs"][0]
    assert run["status"] == "failed"
    assert run["settled_credits"] == 0.0
    assert fake_db.tables["credit_ledger"][0]["status"] == "released"
    assert fake_db.tables["credit_ledger"][0]["metadata"]["released_credits"] == 1.0
    assert fake_db.tables["usage_events"][0]["status"] == "released"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "20.00"
    assert fake_db.tables["visibility_probe_results"][0]["error_code"] == "provider_error"


def test_visibility_probe_worker_endpoint_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", False, raising=False)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/visibility/probes/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={"worker_id": "worker-1"},
    )

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Visibility probe worker is disabled"


def test_visibility_probe_worker_endpoint_requires_configured_secret(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)
    monkeypatch.setattr(engine_service, "VISIBILITY_WORKER_SECRET", "", raising=False)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/visibility/probes/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={"worker_id": "worker-1"},
    )

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Visibility worker is not configured"


def test_visibility_probe_worker_endpoint_rejects_bad_secret(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/visibility/probes/process",
        headers={"x-visibility-worker-secret": "wrong"},
        json={"worker_id": "worker-1"},
    )

    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid visibility worker secret"


def test_visibility_probe_worker_endpoint_processes_bounded_batch(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_VISIBILITY_PROBE_WORKER", True, raising=False)
    fake_db = object()
    calls = []
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    def fake_process(supabase_client, **kwargs):
        calls.append((supabase_client, kwargs))
        return {
            "claimed_count": 1,
            "completed_count": 1,
            "errored_count": 0,
            "completion_error_count": 0,
            "compatibility_error_count": 0,
            "completed_probe_ids": ["probe-1"],
            "refreshed_run_ids": ["run-1"],
        }

    monkeypatch.setattr(engine_service, "_process_visibility_probe_batch", fake_process)

    client = TestClient(engine_service.app)
    for field, values in {
        "limit": [0, 51],
        "lease_seconds": [29, 1801],
        "max_attempts": [0, 11],
    }.items():
        for value in values:
            rejected = client.post(
                "/v1/internal/visibility/probes/process",
                headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
                json={"worker_id": "worker-1", field: value},
            )
            assert rejected.status_code == 422, (field, value)
    assert calls == []
    resp = client.post(
        "/v1/internal/visibility/probes/process",
        headers={"x-visibility-worker-secret": engine_service.VISIBILITY_WORKER_SECRET},
        json={
            "worker_id": "worker-1",
            "platform": "openai",
            "limit": 5,
            "lease_seconds": 120,
            "max_attempts": 2,
        },
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "claimed_count": 1,
        "completed_count": 1,
        "errored_count": 0,
        "completion_error_count": 0,
        "compatibility_error_count": 0,
        "completed_probe_ids": ["probe-1"],
        "refreshed_run_ids": ["run-1"],
    }
    assert calls == [
        (
            fake_db,
            {
                "worker_id": "worker-1",
                "platform": "openai",
                "limit": 5,
                "lease_seconds": 120,
                "max_attempts": 2,
            },
        )
    ]


def test_build_visibility_ca_result_matches_legacy_ac_shape():
    run = {
        "id": "run-1",
        "target_entity": "Example",
        "url": "https://www.example.com/page",
        "competitors": ["Acme"],
        "completed_at": "2026-06-04T12:00:00+00:00",
    }
    ca_result = engine_service._build_visibility_ca_result(
        run,
        [
            {
                "probe_id": "probe-2",
                "ordinal": 1,
                "platform": "openai",
                "model": "gpt-test",
                "prompt": "p1",
                "response_text": "",
                "citations": [],
                "mentioned": False,
                "tokens_used": 0,
                "latency_ms": 1000,
                "error_message": "temporary provider failure",
            },
            {
                "probe_id": "probe-1",
                "ordinal": 0,
                "platform": "openai",
                "model": "gpt-test",
                "prompt": "p0",
                "response_text": "Example is mentioned.",
                "citations": ["https://www.example.com/page"],
                "body_mentions": {"brand_mentioned": True},
                "citation_mentions": {"domain_mentioned": True},
                "mentioned": True,
                "tokens_used": 12,
                "latency_ms": 1250,
                "provider_metadata": {"elapsed_seconds": 1.2},
            },
            {
                "probe_id": "probe-3",
                "ordinal": 2,
                "platform": "perplexity",
                "model": "sonar-test",
                "prompt": "p2",
                "response_text": "Acme is mentioned, but Example is not.",
                "citations": [],
                "body_mentions": {"brand_mentioned": False},
                "citation_mentions": {},
                "competitor_mentions": {"in_body": ["Acme"], "in_citations": []},
                "mentioned": False,
                "tokens_used": 8,
                "latency_ms": 800,
            },
        ],
    )

    assert ca_result["visibility_run_id"] == "run-1"
    assert ca_result["brand_name"] == "Example"
    assert ca_result["url"] == "https://www.example.com/page"
    assert ca_result["domain"] == "example.com"
    assert ca_result["platform"] == "openai,perplexity"
    assert ca_result["model"] == "multiple"
    assert ca_result["analysis_date"] == "2026-06-04T12:00:00+00:00"
    assert ca_result["error"] is None
    assert [item["prompt"] for item in ca_result["results"]] == ["p0", "p1", "p2"]
    assert ca_result["results"][0]["visibility_probe_id"] == "probe-1"
    assert ca_result["results"][1]["error"] == "temporary provider failure"
    assert ca_result["summary"]["attempted_count"] == 3
    assert ca_result["summary"]["total_prompts"] == 2
    assert ca_result["summary"]["errored_count"] == 1
    assert ca_result["summary"]["mentioned_count"] == 1
    assert ca_result["summary"]["mention_rate"] == 50
    assert ca_result["summary"]["overall_score"] == 50
    assert ca_result["summary"]["overall_band"] == "Good"
    assert ca_result["summary"]["competitor_stats"]["Acme"]["total_mentions"] == 1
    assert set(ca_result["platform_results"]) == {"openai", "perplexity"}
    assert ca_result["platform_results"]["openai"]["summary"]["attempted_count"] == 2
    assert ca_result["platform_results"]["openai"]["summary"]["errored_count"] == 1
    assert ca_result["platform_results"]["openai"]["summary"]["overall_score"] == 100
    assert ca_result["platform_results"]["openai"]["summary"]["overall_band"] == "Strong"
    assert ca_result["platform_results"]["perplexity"]["summary"]["mention_rate"] == 0
    assert ca_result["platform_results"]["perplexity"]["summary"]["overall_score"] == 0
    assert ca_result["platform_results"]["perplexity"]["summary"]["overall_band"] == "Critical"
    assert ca_result["total_tokens"] == 20


def test_build_visibility_ca_result_sets_error_when_every_probe_failed():
    ca_result = engine_service._build_visibility_ca_result(
        {
            "id": "run-1",
            "target_entity": "Example",
            "url": "https://example.com",
            "competitors": [],
        },
        [
            {
                "probe_id": "probe-1",
                "ordinal": 0,
                "platform": "grok",
                "prompt": "p0",
                "response_text": "",
                "error_message": "Grok unavailable",
            },
            {
                "probe_id": "probe-2",
                "ordinal": 1,
                "platform": "grok",
                "prompt": "p1",
                "response_text": "",
                "error_message": "Grok unavailable",
            },
        ],
    )

    assert ca_result["error"] == "Grok unavailable; Grok unavailable"
    assert ca_result["summary"]["total_prompts"] == 0
    assert ca_result["summary"]["errored_count"] == 2
    assert "overall_score" not in ca_result["summary"]
    assert "overall_band" not in ca_result["summary"]
    assert ca_result["platform_results"]["grok"]["error"] == "Grok unavailable; Grok unavailable"


def test_format_ci_explanation_is_band_first():
    # Format: "Content Intelligence score <verb> '<Label>'." with the verb picked
    # against the previous run's score; neutral on a first run with no history.
    assert (
        engine_service._format_ci_explanation("Strong", 88)
        == "Content Intelligence score: 'Strong'."
    )
    assert engine_service._format_ci_explanation(None, 88) == "Content Intelligence analysis completed."
    assert engine_service._format_ci_explanation(None, None) == "Analysis completed. Score unavailable."


def test_format_ci_explanation_verb_tracks_previous_score():
    assert (
        engine_service._format_ci_explanation("Good", 81, previous_score=70)
        == "Content Intelligence score improved to 'Good'."
    )
    assert (
        engine_service._format_ci_explanation("Weak", 40, previous_score=70)
        == "Content Intelligence score dropped to 'Weak'."
    )
    assert (
        engine_service._format_ci_explanation("Good", 81, previous_score=81)
        == "Content Intelligence score held at 'Good'."
    )
    # No previous run -> neutral, never "dropped to".
    assert (
        engine_service._format_ci_explanation("Good", 81, previous_score=None)
        == "Content Intelligence score: 'Good'."
    )


def test_ci_score_crossed_alert_threshold_is_strict():
    assert engine_service._ci_score_crossed_alert_threshold(85, 84) is True
    assert engine_service._ci_score_crossed_alert_threshold(85, 85) is False
    assert engine_service._ci_score_crossed_alert_threshold(85, 92) is False
    assert engine_service._ci_score_crossed_alert_threshold(None, 84) is False
    assert engine_service._ci_score_crossed_alert_threshold(85, None) is False


def test_ci_score_crossed_alert_threshold_never_fires_on_first_run():
    """CI alerts should NEVER fire on the first run, even if score is below threshold."""
    # Score is below threshold, but it's the first run → should NOT alert
    assert engine_service._ci_score_crossed_alert_threshold(85, 50, is_first_run=True) is False
    assert engine_service._ci_score_crossed_alert_threshold(70, 30, is_first_run=True) is False
    # Same scores without first_run flag → should alert
    assert engine_service._ci_score_crossed_alert_threshold(85, 50, is_first_run=False) is True
    assert engine_service._ci_score_crossed_alert_threshold(70, 30, is_first_run=False) is True


def test_ci_score_crossed_alert_threshold_normalizes_legacy_numeric_values():
    assert engine_service._canonical_ci_alert_threshold(75) == 70
    assert engine_service._canonical_ci_alert_threshold(60) == 55
    assert engine_service._canonical_ci_alert_threshold(20) == 40
    assert engine_service._ci_score_crossed_alert_threshold(75, 72) is False
    assert engine_service._ci_score_crossed_alert_threshold(75, 69) is True


# ── AC Alert Threshold Tests ────────────────────────────────────────────────


def test_canonical_ac_alert_threshold_validates_values():
    """AC thresholds must be exactly 20, 30, or 50. Invalid values default to 20."""
    # Valid thresholds
    assert engine_service._canonical_ac_alert_threshold(20) == 20
    assert engine_service._canonical_ac_alert_threshold(30) == 30
    assert engine_service._canonical_ac_alert_threshold(50) == 50
    # Invalid thresholds default to 20 (Moderate)
    assert engine_service._canonical_ac_alert_threshold(25) == 20
    assert engine_service._canonical_ac_alert_threshold(0) == 20
    assert engine_service._canonical_ac_alert_threshold(100) == 20
    # None returns None (alerts disabled)
    assert engine_service._canonical_ac_alert_threshold(None) is None
    # String that can be cast to valid int
    assert engine_service._canonical_ac_alert_threshold("30") == 30
    # Invalid string defaults to 20
    assert engine_service._canonical_ac_alert_threshold("invalid") is None


def test_ac_drop_crossed_alert_threshold_basic():
    """AC alert triggers when mention rate drops by at least the threshold (percentage points)."""
    # Drop of exactly 20 points with threshold 20 → triggers
    assert engine_service._ac_drop_crossed_alert_threshold(20, 50, 30) is True
    # Drop of 21 points with threshold 20 → triggers
    assert engine_service._ac_drop_crossed_alert_threshold(20, 50, 29) is True
    # Drop of 19 points with threshold 20 → no trigger
    assert engine_service._ac_drop_crossed_alert_threshold(20, 50, 31) is False
    # Rate increased → no trigger
    assert engine_service._ac_drop_crossed_alert_threshold(20, 30, 50) is False


def test_ac_drop_crossed_alert_threshold_never_fires_on_first_run():
    """AC alerts should NEVER fire when previous_rate is None (first run)."""
    # No previous rate (first run) → never triggers
    assert engine_service._ac_drop_crossed_alert_threshold(20, None, 10) is False
    assert engine_service._ac_drop_crossed_alert_threshold(30, None, 5) is False
    assert engine_service._ac_drop_crossed_alert_threshold(50, None, 0) is False


def test_ac_drop_crossed_alert_threshold_requires_threshold():
    """AC alerts should not fire when no threshold is set."""
    assert engine_service._ac_drop_crossed_alert_threshold(None, 50, 10) is False


def test_ac_drop_crossed_alert_threshold_handles_edge_cases():
    """AC alert handles edge cases like zero rates and exact boundary."""
    # Drop from 30 to 0 with threshold 30 → triggers (drop=30)
    assert engine_service._ac_drop_crossed_alert_threshold(30, 30, 0) is True
    # Drop from 100 to 50 with threshold 50 → triggers (drop=50)
    assert engine_service._ac_drop_crossed_alert_threshold(50, 100, 50) is True
    # Drop from 100 to 51 with threshold 50 → no trigger (drop=49)
    assert engine_service._ac_drop_crossed_alert_threshold(50, 100, 51) is False
    # Current rate is None → no trigger
    assert engine_service._ac_drop_crossed_alert_threshold(20, 50, None) is False


def test_run_managed_has_no_plan_based_run_limit(monkeypatch, credits_not_enforced):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-3",
        "email": "limit@example.com",
    })

    fake_db = _FakeSupabaseClient([
        {
            "id": "00000000-0000-4000-8000-000000000101",
            "user_id": "user-3",
            "url": "example.com",
            "rule": "R",
            "extraction_mode": "ssr",
            "test_type": "content_intelligence",
        }
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    executed = {"called": False}

    def fake_execute_ci_run(**kwargs):
        executed["called"] = True
        return {
            "status": "good",
            "explanation": "ok",
            "url": kwargs["url"],
            "overall_score": 75,
            "overall_band": "Good",
            "ca_result": {},
        }

    monkeypatch.setattr(engine_service, "_execute_ci_run", fake_execute_ci_run)

    client = TestClient(engine_service.app)
    resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})

    assert resp.status_code == 200
    assert executed["called"] is True
    assert len(fake_db.run_inserts) == 1


def test_run_managed_blocks_fourth_active_user_run(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-busy",
        "email": "busy@example.com",
    })

    fake_db = _FakeSupabaseClient([
        {
            "id": "00000000-0000-4000-8000-000000000101",
            "user_id": "user-busy",
            "url": "example.com/content",
            "rule": None,
            "extraction_mode": "ssr",
            "test_type": "content_intelligence",
        }
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_execute_ci_run", lambda **kwargs: (_ for _ in ()).throw(AssertionError("run executed")))

    engine_service._active_managed_runs_by_user["user-busy"] = engine_service._MAX_ACTIVE_MANAGED_RUNS_PER_USER
    try:
        client = TestClient(engine_service.app)
        resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})
    finally:
        engine_service._active_managed_runs_by_user.pop("user-busy", None)

    assert resp.status_code == 429
    detail = resp.json()["detail"]
    assert detail["reason"] == "too_many_active_runs"
    assert detail["message"] == "Please wait for one of your runs to finish."
    assert detail["limit"] == engine_service._MAX_ACTIVE_MANAGED_RUNS_PER_USER
    assert fake_db.run_inserts == []


def test_run_managed_requires_a_supabase_user_token(monkeypatch):
    """A static bearer value is never accepted: saved test runs need a user JWT."""

    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://auth.example.test", raising=False)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: pytest.fail("no storage before auth"))

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/tests/00000000-0000-4000-8000-000000000101/run",
        headers={"Authorization": "Bearer static-shared-token"},
    )

    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid or expired token"


@pytest.mark.parametrize("test_type", [None, "content_intelligence", "ai_citations"])
def test_run_managed_returns_404_for_missing_or_unowned_test(monkeypatch, test_type):
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a: None)
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-4",
        "email": "missing@example.com",
    })
    rows = [] if test_type is None else [{"id": "00000000-0000-4000-8000-000000000101", "user_id": "other-user",
        "test_type": test_type, "url": "https://example.test"}]
    db = _FakeSupabaseClient(rows)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: db)
    work_calls = []
    def forbidden(*args, **kwargs):
        work_calls.append((args, kwargs))
        raise AssertionError("An unowned test must not reach processing or usage")
    monkeypatch.setattr(engine_service, "process_url", forbidden)

    client = TestClient(engine_service.app)
    resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})

    assert resp.status_code == 404
    assert resp.json()["detail"] == "Test not found"
    assert db.run_inserts == []
    assert work_calls == []


def test_run_managed_rejects_unsafe_url_before_usage_and_audits(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-unsafe",
        "email": "unsafe@example.com",
    })

    fake_db = _FakeSupabaseClient([
        {
            "id": "00000000-0000-4000-8000-000000000101",
            "user_id": "user-unsafe",
            "url": "http://169.254.169.254/latest/meta-data/",
            "rule": None,
            "extraction_mode": "ssr",
            "test_type": "content_intelligence",
        }
    ])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})

    assert resp.status_code == 400
    assert fake_db.run_inserts == []
    assert len(fake_db.security_events) == 1
    assert fake_db.security_events[0]["event_type"] == "unsafe_url_rejected"


def test_run_managed_blocks_suspended_profile(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-suspended",
        "email": "suspended@example.com",
    })

    fake_db = _FakeSupabaseClient(
        [
            {
                "id": "00000000-0000-4000-8000-000000000101",
                "user_id": "user-suspended",
                "url": "example.com",
                "rule": None,
                "extraction_mode": "ssr",
                "test_type": "content_intelligence",
            }
        ],
        profiles=[
            {
                "id": "user-suspended",
                "email": "suspended@example.com",
                "suspended_at": "2026-05-19T16:00:00+00:00",
                "suspended_reason": "security_probe",
            }
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.post("/v1/tests/00000000-0000-4000-8000-000000000101/run", headers={"Authorization": "Bearer any-token"})

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Account suspended"
    assert fake_db.run_inserts == []
    assert fake_db.security_events[0]["event_type"] == "blocked_suspended_user"


def test_provider_health_excludes_suspended_users(monkeypatch):
    """Errors from suspended accounts do not count toward shared provider status."""

    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://example.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "SUPABASE_SERVICE_ROLE_KEY", "service-role", raising=False)
    engine_service._provider_health_cache["computed_at"] = 0.0
    engine_service._provider_health_cache["payload"] = None

    suspended_id = "00000000-0000-4000-8000-0000000000aa"
    recent_iso = engine_service.datetime.now(engine_service.timezone.utc).isoformat()
    fake_db = _FakeSupabaseClient(
        [],
        runs=[
            {
                "created_at": recent_iso,
                "user_id": suspended_id,
                "ca_result": {"results": [{"platform": "openai", "error": "503"} for _ in range(5)]},
            },
            {
                "created_at": recent_iso,
                "user_id": "healthy-user",
                "ca_result": {"results": [{"platform": "openai", "response_text": "ok"} for _ in range(5)]},
            },
        ],
        profiles=[
            {"id": "healthy-user", "suspended_at": None},
            {"id": suspended_id, "suspended_at": "2026-05-19T16:00:00+00:00"},
        ],
        visibility_probes=[
            {
                "run_id": "suspended-infra-run",
                "completed_at": recent_iso,
                "user_id": suspended_id,
                "platform": "gemini",
                "status": "errored",
            }
            for _ in range(5)
        ]
        + [
            {
                "run_id": "healthy-infra-run",
                "completed_at": recent_iso,
                "user_id": "healthy-user",
                "platform": "gemini",
                "status": "succeeded",
            }
            for _ in range(3)
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get("/api/provider_health")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["providers"]["openai"]["status"] == "operational"
    assert payload["providers"]["openai"]["sample_size"] == 5
    assert payload["providers"]["gemini"]["status"] == "operational"
    assert payload["providers"]["gemini"]["sample_size"] == 3


def test_provider_health_combines_legacy_and_infrastructure_runs(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_URL",
        "https://example.supabase.co",
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_SERVICE_ROLE_KEY",
        "service-role",
        raising=False,
    )
    engine_service._provider_health_cache["computed_at"] = 0.0
    engine_service._provider_health_cache["payload"] = None

    recent_iso = engine_service.datetime.now(engine_service.timezone.utc).isoformat()
    fake_db = _FakeSupabaseClient(
        [],
        runs=[
            {
                "created_at": recent_iso,
                "user_id": "healthy-user",
                "ca_result": {
                    "results": [
                        {"platform": "openai", "response_text": "ok"} for _ in range(3)
                    ]
                },
            }
        ],
        profiles=[{"id": "healthy-user", "suspended_at": None}],
        visibility_probes=[
            {
                "run_id": "infra-run",
                "completed_at": recent_iso,
                "user_id": "healthy-user",
                "platform": "gemini",
                "status": "succeeded",
            }
            for _ in range(3)
        ],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get("/api/provider_health")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["providers"]["openai"]["status"] == "operational"
    assert payload["providers"]["openai"]["sample_size"] == 3
    assert payload["providers"]["gemini"]["status"] == "operational"
    assert payload["providers"]["gemini"]["sample_size"] == 3


def test_provider_health_returns_well_shaped_fallback_without_supabase(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "", raising=False)
    monkeypatch.setattr(engine_service, "SUPABASE_SERVICE_ROLE_KEY", "", raising=False)
    engine_service._provider_health_cache["computed_at"] = 0.0
    engine_service._provider_health_cache["payload"] = None

    client = TestClient(engine_service.app)
    resp = client.get("/api/provider_health")

    assert resp.status_code == 200
    payload = resp.json()
    assert set(payload["providers"]) == {"perplexity", "openai", "grok", "gemini"}
    assert all(
        provider["status"] == "unknown" for provider in payload["providers"].values()
    )
    assert payload["computed_at"]


def test_provider_health_probe_loader_paginates_past_supabase_row_limit():
    recent_iso = engine_service.datetime.now(engine_service.timezone.utc).isoformat()
    fake_db = _FakeSupabaseClient(
        [],
        visibility_probes=[
            {
                "run_id": f"infra-run-{index // 400}",
                "completed_at": recent_iso,
                "user_id": "healthy-user",
                "platform": "gemini",
                "status": "succeeded",
            }
            for index in range(1200)
        ],
    )

    rows = engine_service._load_recent_provider_health_probes(
        fake_db,
        cutoff_iso=recent_iso,
    )

    assert len(rows) == 1200


def test_provider_health_keeps_legacy_signal_when_probe_read_fails(monkeypatch):
    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_URL",
        "https://example.supabase.co",
        raising=False,
    )
    monkeypatch.setattr(
        engine_service,
        "SUPABASE_SERVICE_ROLE_KEY",
        "service-role",
        raising=False,
    )
    engine_service._provider_health_cache["computed_at"] = 0.0
    engine_service._provider_health_cache["payload"] = None

    recent_iso = engine_service.datetime.now(engine_service.timezone.utc).isoformat()

    class ProbeReadFailureClient(_FakeSupabaseClient):
        def table(self, name):
            if name == "visibility_probes":
                raise RuntimeError("temporary probe read failure")
            return super().table(name)

    fake_db = ProbeReadFailureClient(
        [],
        runs=[
            {
                "created_at": recent_iso,
                "user_id": "healthy-user",
                "ca_result": {
                    "results": [
                        {"platform": "openai", "response_text": "ok"} for _ in range(3)
                    ]
                },
            }
        ],
        profiles=[{"id": "healthy-user", "suspended_at": None}],
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    client = TestClient(engine_service.app)
    resp = client.get("/api/provider_health")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["providers"]["openai"]["status"] == "operational"
    assert payload["providers"]["openai"]["sample_size"] == 3


def test_engine_health_is_public():
    client = TestClient(engine_service.app)
    resp = client.get("/health")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "healthy"
    assert payload["service"] == "sleepwalker-engine"
    assert payload["timestamp"]



def test_cleanup_old_run_dirs_removes_old_keeps_recent(monkeypatch, tmp_path):
    """_cleanup_old_run_dirs removes dirs older than retention and keeps recent ones."""
    from datetime import datetime, timezone

    monkeypatch.setenv("SW_OUTPUT_BASE", str(tmp_path))
    monkeypatch.setattr(engine_service, "_RUN_DIR_RETENTION_DAYS", 7)

    # Create an old directory (20 days ago)
    old_dir = tmp_path / "tenant" / "example.com" / "20260220_120000_T-old"
    old_dir.mkdir(parents=True)
    (old_dir / "data.html").write_text("<html>old</html>")

    # Create a recent directory (today-ish)
    recent_name = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + "_T-new"
    recent_dir = tmp_path / "tenant" / "example.com" / recent_name
    recent_dir.mkdir(parents=True)
    (recent_dir / "data.html").write_text("<html>new</html>")

    engine_service._cleanup_old_run_dirs()

    assert not old_dir.exists(), "Old run dir should have been removed"
    assert recent_dir.exists(), "Recent run dir should be preserved"


def test_cleanup_old_run_dirs_skips_non_timestamp_dirs(monkeypatch, tmp_path):
    """Dirs with non-timestamp names should be silently skipped."""

    monkeypatch.setenv("SW_OUTPUT_BASE", str(tmp_path))
    monkeypatch.setattr(engine_service, "_RUN_DIR_RETENTION_DAYS", 7)

    weird_dir = tmp_path / "tenant" / "host.com" / "not-a-timestamp"
    weird_dir.mkdir(parents=True)

    engine_service._cleanup_old_run_dirs()

    assert weird_dir.exists(), "Non-timestamp dir should not be touched"


def test_scheduled_ci_runs_static_without_a_browser(monkeypatch):
    """Content Intelligence is browser-free: _run_scheduled_ci_test must extract
    statically (allow_browser=False, ssr_only)."""

    process_url_called = []
    captured_kwargs = {}

    def _fake_process_url(*a, **kw):
        process_url_called.append(1)
        captured_kwargs.update(kw)
        return None  # result=None short-circuits downstream LLM analysis

    monkeypatch.setattr(engine_service, "process_url", _fake_process_url)
    # Keep the test from creating real directories under the user's home.
    monkeypatch.setattr(engine_service, "_build_run_dir", lambda *a, **kw: None)

    # Build a fake supabase client that tracks writes
    db_writes = []

    class TrackingClient:
        def table(self, name):
            return TrackingTable(name, db_writes)
        def rpc(self, *a, **kw):
            db_writes.append(("rpc", a, kw))
            class R:
                def execute(self): return _FakeResponse({"already_completed": False})
            return R()

    class TrackingTable:
        def __init__(self, name, writes):
            self.name = name
            self.writes = writes
        def select(self, *a): return self
        def eq(self, *a): return self
        def order(self, *a, **kw): return self
        def limit(self, *a): return self
        def execute(self):
            return _FakeResponse([])  # no previous runs
        def update(self, payload):
            self.writes.append(("update", self.name, payload))
            return self
        def insert(self, payload):
            self.writes.append(("insert", self.name, payload))
            return self
        @property
        def not_(self):
            return self
        def is_(self, *a): return self

    result = engine_service._run_scheduled_ci_test(
        supabase_client=TrackingClient(),
        test={"id": "ci-busy", "user_id": "u1", "url": "https://example.com", "alert_threshold": None,
              "_schedule_claim": "claim-busy"},
        test_id="ci-busy",
        user_id="u1",
        url="https://example.com",
        referer_hdr="https://referrer.example.com/",
        now_iso="2026-03-12T00:00:00+00:00",
    )

    assert result["status"] != "skipped"
    assert process_url_called == [1], "scheduled CI must run statically, without a browser"
    assert captured_kwargs.get("allow_browser") is False, "scheduled CI must extract without a browser"
    assert captured_kwargs.get("extraction_mode") == "ssr_only"

    # SQL integration tests verify atomicity; this check verifies the handoff.
    completion = next(w[1][1] for w in db_writes if w[0] == "rpc" and w[1][0] == "complete_scheduled_test_claim")
    assert completion["p_claim_token"] == "claim-busy"
    assert completion["p_run"]["status"] == "fail"
    assert re.fullmatch(r"\d{4}-\d{2}", completion["p_usage_month"])
    assert completion["p_settled_credits"] == 0


def test_scheduled_ci_test_uses_score_depth(monkeypatch):
    """Scheduled CI should stay lighter than manual full-depth CI by default."""

    fake_db = _FakeSupabaseClient([
        {
            "id": "ci-scheduled",
            "_schedule_claim": "claim-ci",
            "user_id": "u1",
            "url": "https://example.com",
            "test_type": "content_intelligence",
            "alert_threshold": None,
        }
    ])
    monkeypatch.setattr(engine_service, "_build_run_dir", lambda url, test_id=None: "/tmp/ci-run")
    monkeypatch.setattr(
        engine_service,
        "process_url",
        lambda *args, **kwargs: {"ssr": {"http_status": 200, "body_text": {"body_text": "body"}}},
    )
    monkeypatch.setattr(engine_service, "serialize_for_content_analysis", lambda extraction, url: "serialized content view")
    monkeypatch.setattr(
        engine_service,
        "discover_trends",
        lambda content_view, url, language, country: {"industry": "SaaS", "trends": [{"topic": "AI agents"}]},
    )
    monkeypatch.setattr(
        engine_service,
        "score_content",
        lambda content_view, trends, url, prev_scores, language: {
            "overall_score": 74,
            "overall_band": "Good",
            "trend_scores": [],
        },
    )
    monkeypatch.setattr(
        engine_service,
        "generate_ac_prompts",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("scheduled CI should not generate prompts")),
    )

    result = engine_service._run_scheduled_ci_test(
        supabase_client=fake_db,
        test=fake_db.tests["ci-scheduled"],
        test_id="ci-scheduled",
        user_id="u1",
        url="https://example.com",
        referer_hdr="https://referrer.example.com/",
        now_iso="2026-03-12T00:00:00+00:00",
    )

    assert result["status"] == "good"
    completion = next(p for n, p in fake_db.rpc_calls if n == "complete_scheduled_test_claim")
    assert re.fullmatch(r"\d{4}-\d{2}", completion["p_usage_month"])
    inserted = completion["p_run"]
    assert inserted["overall_score"] == 74
    ca_result = inserted["ca_result"]
    assert ca_result["analysis_depth"] == "score"
    assert "delta" in ca_result
    assert "suggested_prompts" not in ca_result
    assert "prompt_satisfaction" not in ca_result


def test_scheduled_ac_test_persists_visibility_rollup(monkeypatch):
    fake_db = _FakeSupabaseClient([
        {
            "id": "ac-scheduled",
            "_schedule_claim": "claim-ac",
            "user_id": "u1",
            "url": "example.com",
            "test_type": "ai_citations",
            "brand_name": "Example",
            "prompts": ["p1", "p2"],
            "ai_platforms": "perplexity",
            "competitors": ["Acme"],
        }
    ])
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_execute_ac_run", lambda **kwargs: {
        "url": "https://example.com",
        "status": "completed",
        "explanation": "Brand mentioned in 1/2 responses (50% mention rate) [PERPLEXITY]",
        "ca_result": {
            # Deliberately stale; scheduled persistence must derive from results.
            "summary": {"total_prompts": 5, "mentioned_count": 1, "mention_rate": 20, "errored_count": 0},
            "results": [
                {
                    "prompt": "p1",
                    "response_text": "Example is mentioned.",
                    "mentioned": True,
                    "citations": ["https://example.com"],
                    "body_mentions": {"brand_mentioned": True},
                    "citation_mentions": {"domain_mentioned": True},
                    "competitor_mentions": {"in_body": [], "in_citations": []},
                },
                {
                    "prompt": "p2",
                    "response_text": "Acme is mentioned instead.",
                    "mentioned": False,
                    "citations": [],
                    "body_mentions": {"brand_mentioned": False},
                    "citation_mentions": {},
                    "competitor_mentions": {"in_body": ["Acme"], "in_citations": []},
                },
                {
                    "prompt": "p3",
                    "response_text": "",
                    "mentioned": False,
                    "error": "503 Service Unavailable",
                    "citations": [],
                },
            ],
        },
    })

    result = engine_service._run_scheduled_ac_test(
        supabase_client=fake_db,
        test=fake_db.tests["ac-scheduled"],
        test_id="ac-scheduled",
        user_id="u1",
        url="https://example.com",
        now_iso="2026-03-12T00:00:00+00:00",
    )

    assert result["status"] == "completed"
    completion = next(p for n, p in fake_db.rpc_calls if n == "complete_scheduled_test_claim")
    assert re.fullmatch(r"\d{4}-\d{2}", completion["p_usage_month"])
    inserted = completion["p_run"]
    assert inserted["overall_score"] == 50
    assert inserted["overall_band"] == "Good"
    assert inserted["ca_result"]["summary"]["mention_rate"] == 50
    assert inserted["ca_result"]["summary"]["overall_score"] == 50
    assert inserted["ca_result"]["summary"]["overall_band"] == "Good"


def test_scheduled_ac_test_skips_when_no_credits(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(
        engine_service,
        "_execute_ac_run",
        lambda **kwargs: pytest.fail("scheduled AC should not execute without credits"),
    )

    fake_db = _VisibilityFakeClient(
        tests=[
            {
                "id": "ac-no-credits",
                "user_id": "user-1",
                "url": "example.com",
                "test_type": "ai_citations",
                "brand_name": "Example",
                "prompts": ["best example tools"],
                "ai_platforms": "perplexity",
                "schedule": "daily",
            }
        ],
        credit_grants=[
            {
                "id": "grant-empty",
                "user_id": "user-1",
                "remaining_credit_units": "0.00",
            }
        ],
    )

    result = engine_service._run_scheduled_test(
        fake_db,
        fake_db.tables["tests"][0],
    )

    assert result == {
        "test_id": "ac-no-credits",
        "status": "skipped",
        "reason": "insufficient_credits",
        "required_credits": 1.0,
        "available_credits": 0.0,
    }
    assert fake_db.tables["runs"] == []


def test_scheduled_ac_test_skips_when_no_credits_with_enforcement_disabled(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", False, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(
        engine_service,
        "_execute_ac_run",
        lambda **kwargs: pytest.fail("scheduled AC should not execute without credits when enforcement is disabled"),
    )

    fake_db = _VisibilityFakeClient(
        tests=[
            {
                "id": "ac-no-credits-flag-off",
                "user_id": "user-1",
                "url": "example.com",
                "test_type": "ai_citations",
                "brand_name": "Example",
                "prompts": ["best example tools"],
                "ai_platforms": "perplexity",
                "schedule": "daily",
            }
        ],
        credit_grants=[
            {
                "id": "grant-empty",
                "user_id": "user-1",
                "remaining_credit_units": "0.00",
            }
        ],
    )

    result = engine_service._run_scheduled_test(
        fake_db,
        fake_db.tables["tests"][0],
    )

    assert result == {
        "test_id": "ac-no-credits-flag-off",
        "status": "skipped",
        "reason": "insufficient_credits",
        "available_credits": 0.0,
    }
    assert fake_db.tables["runs"] == []
    assert fake_db.tables["action_decisions"] == []
    assert fake_db.tables["usage_events"] == []
    assert fake_db.tables["credit_ledger"] == []


def test_scheduled_ac_test_settles_reserved_credits(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_fetch_previous_ac_mention_rate", lambda sc, test_id: None)
    monkeypatch.setattr(engine_service, "_execute_ac_run", lambda **kwargs: {
        "url": "https://example.com",
        "status": "completed",
        "explanation": "Brand mentioned.",
        "ca_result": {
            "results": [
                {
                    "prompt": "p1",
                    "response_text": "Example is mentioned.",
                    "mentioned": True,
                    "citations": ["https://example.com"],
                    "body_mentions": {"brand_mentioned": True},
                    "citation_mentions": {"domain_mentioned": True},
                    "competitor_mentions": {"in_body": [], "in_citations": []},
                },
                {
                    "prompt": "p2",
                    "response_text": "Example is mentioned again.",
                    "mentioned": True,
                    "citations": [],
                    "body_mentions": {"brand_mentioned": True},
                    "citation_mentions": {},
                    "competitor_mentions": {"in_body": [], "in_citations": []},
                },
            ],
        },
    })

    fake_db = _VisibilityFakeClient(
        tests=[
            {
                "id": "ac-scheduled-billed",
                "_schedule_claim": "claim-billed",
                "user_id": "user-1",
                "url": "example.com",
                "test_type": "ai_citations",
                "brand_name": "Example",
                "prompts": ["p1", "p2"],
                "ai_platforms": "perplexity",
                "schedule": "daily",
            }
        ],
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "5.00"}],
    )

    result = engine_service._run_scheduled_test(fake_db, fake_db.tables["tests"][0])

    assert result["status"] == "completed"
    assert result["billing"]["status"] == "settled"
    assert result["billing"]["settled_credits"] == "2.00"
    assert result["billing"]["released_credits"] == "0.00"
    assert fake_db.tables["action_decisions"][0]["source"] == "scheduler"
    assert fake_db.tables["action_decisions"][0]["actor_type"] == "scheduler"
    assert fake_db.tables["usage_events"][0]["source"] == "scheduler"
    assert fake_db.tables["usage_events"][0]["status"] == "settled"
    assert fake_db.tables["credit_ledger"][0]["status"] == "settled"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "3.00"


def test_scheduled_ac_test_releases_reserved_credits_on_failed_run(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_fetch_previous_ac_mention_rate", lambda sc, test_id: None)
    monkeypatch.setattr(engine_service, "_execute_ac_run", lambda **kwargs: {
        "url": "https://example.com",
        "status": "fail",
        "explanation": "Provider failed.",
        "ca_result": {"results": []},
    })

    fake_db = _VisibilityFakeClient(
        tests=[
            {
                "id": "ac-scheduled-release",
                "_schedule_claim": "claim-release",
                "user_id": "user-1",
                "url": "example.com",
                "test_type": "ai_citations",
                "brand_name": "Example",
                "prompts": ["p1"],
                "ai_platforms": "perplexity",
                "schedule": "daily",
            }
        ],
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": "5.00"}],
    )

    result = engine_service._run_scheduled_test(fake_db, fake_db.tables["tests"][0])

    assert result["status"] == "fail"
    assert result["billing"]["status"] == "released"
    assert result["billing"]["settled_credits"] == "0.00"
    assert result["billing"]["released_credits"] == "1.00"
    assert fake_db.tables["usage_events"][0]["status"] == "released"
    assert fake_db.tables["credit_ledger"][0]["status"] == "released"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "5.00"


def test_scheduler_tick_respects_batch_size(monkeypatch):
    """scheduler_tick should only process SCHEDULER_BATCH_SIZE tests even if more are due."""

    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)
    monkeypatch.setattr(engine_service, "SCHEDULER_BATCH_SIZE", 2)

    # Create 5 due tests (all daily, never run)
    all_tests = [
        {"id": f"sched-{i}", "user_id": "u1", "url": f"https://example{i}.com",
         "rule": "R", "extraction_mode": "ssr", "test_type": "content_intelligence",
         "schedule": "daily", "last_run": None}
        for i in range(5)
    ]

    class FakeSchedulerClient:
        def rpc(self, name, params=None):
            if name == "claim_due_scheduled_test":
                row = all_tests.pop(0) if all_tests else None
                if row:
                    row["_schedule_claim"] = "claim-" + row["id"]
                return SimpleNamespace(execute=lambda: _FakeResponse(row))
            assert name in {"finish_scheduled_test_claim", "reconcile_credit_settlements"}
            return SimpleNamespace(execute=lambda: _FakeResponse(True))

    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: FakeSchedulerClient())

    run_calls = []
    def fake_run_scheduled_test(supabase_client, test):
        run_calls.append(test["id"])
        return {"test_id": test["id"], "status": "pass"}

    monkeypatch.setattr(engine_service, "_run_scheduled_test", fake_run_scheduled_test)
    monkeypatch.setattr(engine_service, "_cleanup_old_run_dirs", lambda: None)

    client = TestClient(engine_service.app)
    resp = client.post("/v1/scheduler/tick", headers={"x-scheduler-secret": engine_service.SCHEDULER_SECRET})

    assert resp.status_code == 200
    data = resp.json()
    assert data["tests_checked"] == 2
    assert data["tests_run"] == 2  # batch size
    assert len(data["results"]) == 2
    assert run_calls == ["sched-0", "sched-1"]


def test_scheduler_tick_skips_when_a_tick_is_already_running(monkeypatch):
    """The process-local lock skips overlapping ticks in this engine instance.

    This does not prove shared ownership across multiple engine processes.
    """

    monkeypatch.setattr(engine_service, "_init_engine", lambda: None)

    def _should_not_run():
        raise AssertionError(
            "_get_supabase_client must not be called while another tick holds the lock"
        )

    monkeypatch.setattr(engine_service, "_get_supabase_client", _should_not_run)

    client = TestClient(engine_service.app)
    assert engine_service._scheduler_tick_lock.acquire(blocking=False)
    try:
        resp = client.post(
            "/v1/scheduler/tick", headers={"x-scheduler-secret": engine_service.SCHEDULER_SECRET}
        )
    finally:
        engine_service._scheduler_tick_lock.release()

    assert resp.status_code == 200
    assert resp.json() == {"tests_checked": 0, "tests_run": 0, "results": []}


def test_internal_mcp_list_endpoints_forward_starting_after(monkeypatch):
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: object())
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a, **k: None)
    monkeypatch.setattr(engine_service, "_require_toolbox_action_endpoints_enabled", lambda: None)
    monkeypatch.setattr(engine_service, "_require_visibility_action_endpoints_enabled", lambda: None)

    captured = {}

    def fake_content_list(_client, **kwargs):
        captured["content"] = kwargs
        return engine_service.ContentRunListResponse(runs=[], limit=20)

    def fake_visibility_list(_client, **kwargs):
        captured["visibility"] = kwargs
        return engine_service.VisibilityRunListResponse(runs=[], limit=20)

    monkeypatch.setattr(engine_service, "_list_content_runs_for_user", fake_content_list)
    monkeypatch.setattr(engine_service, "_list_visibility_runs_for_user", fake_visibility_list)

    client = TestClient(engine_service.app)
    headers = {"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET}

    resp = client.post(
        "/v1/internal/mcp/content-intelligence/runs/list",
        headers=headers,
        json={"user_id": "user-1", "starting_after": "run-cursor-1"},
    )
    assert resp.status_code == 200
    assert captured["content"]["starting_after"] == "run-cursor-1"

    resp = client.post(
        "/v1/internal/mcp/visibility/runs/list",
        headers=headers,
        json={"user_id": "user-1", "starting_after": "run-cursor-2"},
    )
    assert resp.status_code == 200
    assert captured["visibility"]["starting_after"] == "run-cursor-2"

    # Omitted cursor still normalizes to None instead of an empty string.
    resp = client.post(
        "/v1/internal/mcp/visibility/runs/list",
        headers=headers,
        json={"user_id": "user-1"},
    )
    assert resp.status_code == 200
    assert captured["visibility"]["starting_after"] is None


def test_internal_mcp_run_result_points_direct_url_runs_at_status_tools(monkeypatch):
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a: None)

    class _Table:
        def __init__(self, name):
            self._name = name

        def select(self, *_args, **_kwargs):
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def limit(self, *_args, **_kwargs):
            return self

        def single(self):
            return self

        def execute(self):
            if self._name == "runs":
                raise Exception("PGRST116: JSON object requested, multiple (or no) rows returned")
            if self._name == "content_runs":
                return type("R", (), {"data": [{"id": "00000000-0000-4000-8000-000000000101"}]})()
            return type("R", (), {"data": []})()

    class _Client:
        def table(self, name):
            return _Table(name)

    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _Client())

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/runs/by-id/00000000-0000-4000-8000-000000000101",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1"},
    )

    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert "direct-URL run" in detail
    assert "get_sleepwalker_content_run_status" in detail


# --- browserless content extraction: challenge and substance guards ---


def test_internal_mcp_serialize_blocks_bot_challenge_unbilled(monkeypatch, credits_not_enforced):
    """Classify a detected bot challenge as blocked and non-billable.

    Credit enforcement is off here; actual refunds need transaction coverage.
    """

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {
        "http_status": 200,
        "challenge_detected": True,
        "challenge_resolved": False,
        "challenge_vendor": "cloudflare",
    }})

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 200
    payload = resp.json()["serialization"]
    assert payload["blocked"] is True
    assert payload["blocked_reason"] == "bot_challenge"
    assert payload["challenge_vendor"] == "cloudflare"
    assert "bot challenge" in payload["blocked_message"].lower()
    assert payload["billing"]["billable"] is False


def test_internal_mcp_serialize_stub_content_view_is_non_billable(monkeypatch, credits_not_enforced):
    """A content view that is only the header stub must not bill."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    # No title, no body: the real serializer emits only the header stub, which
    # is longer than 50 chars once the URL is included, but is not billable.
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {
        "http_status": 200,
        "metacontent": {},
        "body_text": {},
    }})

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1",
              "url": "example.com/a/rather/long/path/to/inflate/the/stub/length"},
    )

    assert resp.status_code == 200
    payload = resp.json()["serialization"]
    assert payload.get("serialization_issue") is True
    assert payload["issue_kind"] == "empty_content_view"
    assert payload["billing"]["billable"] is False


def test_ci_analysis_denies_bot_challenge():
    """CI must map a challenge interstitial to denied, not score it."""

    result = engine_service._run_ci_analysis_from_extraction(
        url="https://example.com",
        extraction={
            "http_status": 200,
            "challenge_detected": True,
            "challenge_resolved": False,
            "challenge_vendor": "cloudflare",
        },
        prev_scores=None,
        prev_ca_result=None,
        language=None,
        country=None,
        analysis_depth="score",
        include_delta=False,
        log_context="test CI",
    )

    assert result["status"] == "denied"
    assert result["overall_band"] == "denied"
    assert result["overall_score"] is None
    assert "bot challenge" in result["explanation"].lower()


def test_ci_analysis_resets_baseline_when_engine_changes(monkeypatch):
    """Scores from browser-era runs must not produce cross-engine deltas."""

    monkeypatch.setattr(engine_service, "serialize_for_content_analysis",
                        lambda extraction, url: "## Page: T\nreal content here")
    monkeypatch.setattr(engine_service, "discover_trends",
                        lambda *a, **kw: {"industry": "x", "trends": [], "citations": [], "error": None})
    captured = {}

    def fake_score(content_view, trends, url=None, prev_scores=None, language=None):
        captured["prev_scores"] = prev_scores
        return {"overall_score": 80, "overall_band": "good"}

    monkeypatch.setattr(engine_service, "score_content", fake_score)

    prev_ca = {"scores": {"overall_score": 95, "overall_band": "excellent"}}  # browser era: no stamp
    result = engine_service._run_ci_analysis_from_extraction(
        url="https://example.com",
        extraction={"http_status": 200, "metacontent": {"title": "T"}},
        prev_scores={"overall_score": 95},
        prev_ca_result=prev_ca,
        language=None,
        country=None,
        analysis_depth="score",
        include_delta=True,
        log_context="test CI",
    )

    ca = result["ca_result"]
    assert ca["extraction_engine"] == "static"
    assert captured["prev_scores"] is None, "browser-era scores must not anchor static scoring"
    assert ca["delta"]["baseline_reset"] is True
    assert ca["delta"]["baseline_reset_reason"] == "extraction_engine_changed"
    assert ca["delta"]["previous_extraction_engine"] == "browser"

    # Same engine on both sides: normal comparison, no reset.
    prev_ca_static = {"extraction_engine": "static",
                      "scores": {"overall_score": 70, "overall_band": "good"}}
    result2 = engine_service._run_ci_analysis_from_extraction(
        url="https://example.com",
        extraction={"http_status": 200, "metacontent": {"title": "T"}},
        prev_scores={"overall_score": 70},
        prev_ca_result=prev_ca_static,
        language=None,
        country=None,
        analysis_depth="score",
        include_delta=True,
        log_context="test CI",
    )
    assert "baseline_reset" not in result2["ca_result"]["delta"]
    assert captured["prev_scores"] == {"overall_score": 70}


def _challenge_ssr_envelope(*a, **kw):
    return {"ssr": {
        "http_status": 200,
        "challenge_detected": True,
        "challenge_resolved": False,
        "challenge_vendor": "cloudflare",
    }}


def _mcp_guard_env(monkeypatch):
    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(engine_service, "process_url", _challenge_ssr_envelope)


def test_internal_mcp_trends_block_bot_challenge_unbilled(monkeypatch, credits_not_enforced):
    _mcp_guard_env(monkeypatch)
    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/trends/discover",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )
    assert resp.status_code == 200
    payload = resp.json()["trend_discovery"]
    assert payload["blocked"] is True
    assert payload["blocked_reason"] == "bot_challenge"
    assert payload["billing"]["billable"] is False


def test_internal_mcp_score_blocks_bot_challenge_unbilled(monkeypatch, credits_not_enforced):
    _mcp_guard_env(monkeypatch)
    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/content/score",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )
    assert resp.status_code == 200
    payload = resp.json()["content_score"]
    assert payload["blocked"] is True
    assert payload["blocked_reason"] == "bot_challenge"
    assert payload["billing"]["billable"] is False


def test_internal_mcp_prompts_block_bot_challenge_unbilled(monkeypatch, credits_not_enforced):
    _mcp_guard_env(monkeypatch)
    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/visibility/prompts/suggest",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com", "brand_name": "Acme"},
    )
    assert resp.status_code == 200
    payload = resp.json()["prompt_suggestion"]
    assert payload["blocked"] is True
    assert payload["blocked_reason"] == "bot_challenge"
    assert payload["prompts"] == []
    assert payload["billing"]["billable"] is False


def test_execute_ci_run_threads_prev_ca_result(monkeypatch):
    """All CI paths (not just scheduled) must give the analysis pipeline the
    previous ca_result so the extraction-engine baseline reset can fire."""

    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {"http_status": 200}})
    monkeypatch.setattr(engine_service, "_build_run_dir", lambda *a, **kw: None)
    captured = {}

    def fake_analysis(**kwargs):
        captured.update(kwargs)
        return {"url": kwargs["url"], "status": "good", "explanation": "",
                "overall_score": 80, "overall_band": "good", "ca_result": {}}

    monkeypatch.setattr(engine_service, "_run_ci_analysis_from_extraction", fake_analysis)

    prev_ca = {"scores": {"overall_score": 95}}
    engine_service._execute_ci_run(
        "https://example.com",
        test_id="t1",
        prev_scores={"overall_score": 95},
        prev_ca_result=prev_ca,
    )
    assert captured["prev_ca_result"] is prev_ca


def test_internal_mcp_score_stub_content_is_refused_unbilled(monkeypatch, credits_not_enforced):
    """The score endpoint must refuse header-stub content views, even when the
    URL alone is long enough to pass a naive 50-char length check."""

    monkeypatch.setattr(engine_service, "ENABLE_TOOLBOX_ACTION_ENDPOINTS", True, raising=False)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": "user-1", "email": "u@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {
        "http_status": 200, "metacontent": {}, "body_text": {},
    }})

    client = TestClient(engine_service.app)
    resp = client.post(
        "/v1/internal/mcp/content-intelligence/content/score",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": "user-1", "token_id": "tok-1",
              "url": "example.com/a/rather/long/path/that/inflates/stub/length/beyond/fifty"},
    )
    assert resp.status_code == 200
    payload = resp.json()["content_score"]
    assert payload.get("content_score_issue") is True
    assert payload["issue_kind"] == "insufficient_content"
    assert payload["billing"]["billable"] is False


def test_mcp_run_summary_suppresses_cross_engine_comparison():
    """Summaries must not report the engine switch as a score regression."""

    test = {"test_type": "content_intelligence", "name": "t", "url": "https://example.com"}
    browser_era_run = {
        "id": "r1", "test_id": "t1", "status": "completed",
        "overall_score": 80, "overall_band": "Good",
        "ca_result": {"scores": {"overall_score": 80, "overall_band": "Good"}},
    }
    static_run = {
        "id": "r2", "test_id": "t1", "status": "completed",
        "overall_score": 40, "overall_band": "Weak",
        "ca_result": {
            "extraction_engine": "static",
            "scores": {"overall_score": 40, "overall_band": "Weak"},
            "delta": {"baseline_reset": True},
        },
    }

    summary = engine_service._build_mcp_run_summary(static_run, test, browser_era_run)
    assert summary.get("baseline_reset") is True
    assert summary["delta_overall_score"] is None, "cross-engine delta must be suppressed"
    assert summary["band_changed"] is False
    assert "overall score changed by -40 points" not in summary["meaningful_change_reasons"]
    assert "overall band changed" not in summary["meaningful_change_reasons"]

    # Same engine on both sides: normal comparison still works.
    static_prev = {
        "id": "r0", "test_id": "t1", "status": "completed",
        "ca_result": {"extraction_engine": "static",
                      "scores": {"overall_score": 70, "overall_band": "Good"}},
        "overall_score": 70, "overall_band": "Good",
    }
    summary2 = engine_service._build_mcp_run_summary(static_run, test, static_prev)
    assert summary2.get("baseline_reset") is None
    assert summary2["delta_overall_score"] == -30


def test_scheduled_ci_alert_suppressed_on_engine_switch(monkeypatch):
    """The band alert must not fire on the baseline-reset transition run."""

    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {"http_status": 200}})
    monkeypatch.setattr(engine_service, "_build_run_dir", lambda *a, **kw: None)
    monkeypatch.setattr(engine_service, "_persist_scheduled_run", lambda *a, **kw: True)
    monkeypatch.setattr(
        engine_service, "_fetch_previous_ca_result",
        lambda *a, **kw: {"scores": {"overall_score": 78, "overall_band": "Good"}},  # browser era
    )

    def fake_analysis(**kwargs):
        return {
            "url": kwargs["url"], "status": "weak", "explanation": "x",
            "overall_score": 40, "overall_band": "Weak",
            "ca_result": {"extraction_engine": "static",
                          "scores": {"overall_score": 40},
                          "delta": {"baseline_reset": True}},
        }

    monkeypatch.setattr(engine_service, "_run_ci_analysis_from_extraction", fake_analysis)

    notified = []
    monkeypatch.setattr(engine_service, "notify_test_result",
                        lambda **kw: notified.append(kw) or {"email_sent": True, "slack_sent": False})

    class _Client:
        def table(self, name):
            return self
        def select(self, *a): return self
        def eq(self, *a): return self
        def single(self): return self
        def order(self, *a, **kw): return self
        def limit(self, *a): return self
        def update(self, *a): return self
        def insert(self, *a): return self
        def execute(self): return _FakeResponse([])
        def rpc(self, *a, **kw): return self

    result = engine_service._run_scheduled_ci_test(
        supabase_client=_Client(),
        test={"id": "t1", "user_id": "u1", "url": "https://example.com", "alert_threshold": 70},
        test_id="t1",
        user_id="u1",
        url="https://example.com",
        referer_hdr="https://referrer.example.com/",
        now_iso="2026-07-22T00:00:00+00:00",
    )

    assert result["overall_score"] == 40
    assert notified == [], "alert must not fire on the engine-switch transition run"
