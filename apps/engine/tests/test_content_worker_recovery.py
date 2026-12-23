from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
import threading

import pytest

import engine_service as engine
from tests.test_engine_service import _VisibilityFakeClient


@pytest.mark.parametrize("table", ["runs", "content_runs"])
def test_late_failure_cannot_overwrite_or_refund_newer_worker(table):
    metadata = {"mcp": {"worker_id": "new", "source": "mcp",
        "billing": {"credits_enforced": True, "action_decision_id": "action", "estimated_credits": 3}}}
    row = {"id": "run", "status": "running", "worker_id": "new", "ca_result": metadata,
           "metadata": {"credits_enforced": True}, "test_id": "test"}
    db = _VisibilityFakeClient(**{table: [row]})
    before = deepcopy(db.tables[table])
    fn = engine._fail_content_run if table == "runs" else engine._fail_standalone_content_run
    with pytest.raises(engine._LostContentClaim):
        fn(db, row, worker_id="old", message="late failure")
    assert db.tables[table] == before
    assert all(name != "record_credit_settlement" for name, _ in db.rpc_calls)


def test_saved_batch_uses_database_selection_and_unique_generation(monkeypatch):
    rows = [{"id": str(i), "status": "queued", "ca_result": {"mcp": {
        "source": "mcp", "action": "content_intelligence.runs.create"}}} for i in range(2)]
    db = _VisibilityFakeClient(runs=rows)
    def process(client, row, *, worker_id):
        assert row["ca_result"]["mcp"]["worker_id"] == worker_id
        return {"run_id": row["id"]}
    monkeypatch.setattr(engine, "_process_claimed_content_run", process)
    result = engine._process_saved_content_run_batch(db, worker_id="worker", limit=2, lease_seconds=60)
    assert result["completed_count"] == 2
    calls = [p for n, p in db.rpc_calls if n == "claim_saved_content_run"]
    assert len({p["p_worker_id"] for p in calls}) == 2
    assert all(p["p_worker_id"].startswith("worker:") and p["p_lease_seconds"] == 60 for p in calls)


def test_standalone_batch_claims_one_at_a_time(monkeypatch):
    db = _VisibilityFakeClient(content_runs=[{"id": str(i), "status": "queued"} for i in range(3)])
    order = []
    def process(client, row, *, worker_id):
        assert sum(r["status"] == "running" for r in client.tables["content_runs"]) == 1
        client.table("content_runs").update({"status": "completed"}).eq("id", row["id"]).execute()
        order.append(worker_id)
        return {"run_id": row["id"]}
    monkeypatch.setattr(engine, "_process_claimed_standalone_content_run", process)
    result = engine._process_standalone_content_run_batch(db, worker_id="same-process", limit=3, lease_seconds=60)
    assert result["completed_count"] == 3
    assert len(set(order)) == 3
    assert all(params["p_limit"] == 1 for name, params in db.rpc_calls if name == "claim_content_runs")


@pytest.mark.parametrize("table", ["runs", "content_runs"])
def test_lease_renewal_is_fenced(table):
    row = {"id": "run", "status": "running", "worker_id": "new", "ca_result": {"mcp": {"worker_id": "new"}}}
    db = _VisibilityFakeClient(**{table: [row]})
    before = deepcopy(db.tables[table])
    lease = engine._ContentRunLease(db, table, row, "old", 60)
    lease.stop = Mock()
    lease.stop.wait.side_effect = [False, True]
    lease._renew()
    assert db.tables[table] == before


def test_billing_outage_reports_pending_without_refunding_completed_work(monkeypatch):
    calls = []
    class Rpc:
        def __init__(self, name): self.name = name
        def execute(self):
            calls.append(self.name)
            if self.name == "apply_credit_settlement": raise RuntimeError("synthetic storage outage")
            return SimpleNamespace(data={"status": "pending"})
    db = SimpleNamespace(rpc=lambda name, params: Rpc(name))
    context = {"action_decision_id": "action", "estimated_credits": Decimal(3)}
    release = Mock(side_effect=AssertionError("Must not refund completed work"))
    monkeypatch.setattr(engine, "_release_one_off_action_credits_safely", release)
    with engine._OneOffBillingGuard(db, context) as guard:
        result = guard.finalize({"result": "completed analysis"}, billable=True, reason="completed")
    assert result["billing"]["status"] == "pending"
    assert result["billing"]["settled_credits"] == "0.00"
    assert calls == ["record_credit_settlement", "apply_credit_settlement"]
    release.assert_not_called()


def test_failed_outcome_record_does_not_refund_completed_work(monkeypatch):
    db = SimpleNamespace(rpc=Mock(side_effect=RuntimeError("database unavailable")))
    release = Mock()
    monkeypatch.setattr(engine, "_release_one_off_action_credits_safely", release)
    with pytest.raises(engine.HTTPException):
        with engine._OneOffBillingGuard(db, {"action_decision_id": "action", "estimated_credits": Decimal(3)}) as guard:
            guard.finalize({}, billable=True, reason="completed")
    release.assert_not_called()


def test_heartbeat_runs_while_processing_is_blocked_and_stops_on_exit(monkeypatch):
    monkeypatch.setattr(engine, "_LEASE_RENEWAL_MIN_SECONDS", 0.05)
    renewed = threading.Event()
    workers = []
    def renew():
        workers.append(threading.current_thread())
        renewed.set()
    with engine._lease_heartbeat(renew, 1):
        assert renewed.wait(20), "Lease must renew during work, not only between jobs"
    assert workers
    assert all(not worker.is_alive() for worker in workers)
