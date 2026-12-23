from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import engine_service as engine
from tests.test_engine_service import _VisibilityFakeClient, _normalize_public_test_url


@pytest.mark.parametrize('source,depth,price', [('scheduler', 'score', 3), ('api', 'full', 6)])
def test_ci_reservation_matches_execution_depth(monkeypatch, source, depth, price):
    reserve = Mock(return_value={})
    monkeypatch.setattr(engine, '_reserve_one_off_action_credits', reserve)
    engine._reserve_managed_run_credits(object(), {'user_id': 'user'},
        test={'id': 'test', 'url': 'https://example.test'}, test_type='content_intelligence', actor_source=source)
    assert reserve.call_args.kwargs['estimated_credits'] == Decimal(price)
    assert reserve.call_args.kwargs['requested_work']['analysis_depth'] == depth


def test_scheduler_claim_failure_never_reaches_provider(monkeypatch):
    monkeypatch.setattr(engine, 'ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT', True)
    monkeypatch.setattr(engine, '_normalize_url', _normalize_public_test_url)
    execute = Mock(side_effect=AssertionError('Unclaimed work must not execute'))
    monkeypatch.setattr(engine, '_execute_ac_run', execute)
    row = {'id': 'test', 'user_id': 'user', 'url': 'https://example.test', 'test_type': 'ai_citations',
           'brand_name': 'Example', 'prompts': ['example'], '_schedule_claim': 'claim'}
    db = _VisibilityFakeClient(tests=[row], profiles=[{'id': 'user', 'suspended_at': None}],
        credit_grants=[{'id': 'grant', 'user_id': 'user', 'remaining_credit_units': '10'}])
    def rpc(name, params):
        assert name == 'start_scheduled_test_claim'
        assert params['p_claim_token'] == 'claim'
        raise RuntimeError('Synthetic start response lost')
    db.rpc = rpc
    result = engine._run_scheduled_test(db, row)
    assert result['reason'] == 'credit_storage_unavailable'
    execute.assert_not_called()


def test_scheduler_failed_result_write_holds_claim_without_refund(monkeypatch):
    row = {'id': 'test', 'user_id': 'user', 'url': 'https://example.test', 'test_type': 'ai_citations',
           'brand_name': 'Example', 'prompts': ['example'], '_schedule_claim': 'claim'}
    context = {'action_decision_id': 'action', 'estimated_credits': Decimal(1), 'reserved_credits': Decimal(1)}
    calls = []
    def rpc(name, params):
        calls.append((name, params))
        if name in ('close_interrupted_scheduled_tests', 'release_interrupted_actions'):
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=0))
        if name == 'claim_due_scheduled_test':
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=row))
        if name == 'complete_scheduled_test_claim':
            assert params['p_settled_credits'] == 1
            raise RuntimeError('Synthetic result write failure')
        assert name == 'finish_scheduled_test_claim'
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=True))
    db = SimpleNamespace(rpc=rpc)
    monkeypatch.setattr(engine, 'get_database', lambda: db)
    monkeypatch.setattr(engine, 'SCHEDULER_BATCH_SIZE', 1)
    monkeypatch.setattr(engine, '_reconcile_credit_settlements', lambda *a: None)
    monkeypatch.setattr(engine, '_cleanup_old_run_dirs', lambda: None)
    monkeypatch.setattr(engine, '_maybe_prune_audit_events', lambda *a: None)
    monkeypatch.setattr(engine, '_enforce_profile_not_suspended', lambda *a: None)
    monkeypatch.setattr(engine, '_normalize_url', _normalize_public_test_url)
    monkeypatch.setattr(engine, '_reserve_managed_run_credits', lambda *a, **kw: context)
    monkeypatch.setattr(engine, 'ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT', True)
    monkeypatch.setattr(engine, '_fetch_previous_ac_mention_rate', lambda *a: None)
    monkeypatch.setattr(engine, '_execute_ac_run', lambda **kw: {
        'url': row['url'], 'status': 'completed', 'explanation': 'Synthetic result', 'ca_result': {}})
    refund = Mock()
    monkeypatch.setattr(engine, '_release_one_off_action_credits_safely', refund)
    result = engine._scheduler_tick_locked()
    assert result.results[0]['reason'] == 'scheduled_work_interrupted'
    assert [n for n, _ in calls] == [
        'close_interrupted_scheduled_tests', 'release_interrupted_actions', 'claim_due_scheduled_test',
        'complete_scheduled_test_claim', 'finish_scheduled_test_claim']
    assert calls[-1][1]['p_claim_token'] == 'claim'
    assert calls[-1][1]['p_reason'] == 'scheduled_work_interrupted'
    refund.assert_not_called()


def test_scheduled_failed_outcome_retains_original_reservation_metadata():
    rpc = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data={'already_completed': False})))
    test = {'id': 'test', '_schedule_claim': 'claim', '_schedule_billing': {
        'action_decision_id': 'action', 'estimated_credits': Decimal(3), 'reserved_credits': Decimal(3)}}
    assert engine._persist_scheduled_run(SimpleNamespace(rpc=rpc), test, {'status': 'fail'})
    payload = rpc.call_args.args[1]
    assert payload['p_settled_credits'] == 0
    # The month argument is ignored by the database but stays in the signature.
    assert len(payload['p_usage_month']) == 7 and payload['p_usage_month'][4] == '-'
    assert payload['p_run']['ca_result']['mcp']['billing']['estimated_credits'] == '3.00'
    assert payload['p_run']['ca_result']['mcp']['billing']['reserved_credits'] == '3.00'
