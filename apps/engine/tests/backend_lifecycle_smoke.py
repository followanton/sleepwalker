"""Real ASGI handlers + Python REST SDK + local PostgREST/SQL, synthetic providers.

Launched only by the database harness (tests/db/backend-lifecycle.mjs) when
SW_TEST_POSTGREST and SW_TEST_PYTHON are set, never by normal pytest. The
harness builds a disposable database from supabase/migrations (the single
baseline migration) and starts a loopback PostgREST. External DNS and sockets
are denied before importing application code.
"""
import ipaddress
import os
import secrets
import socket
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import uuid4

url = os.environ['SW_TEST_REST_URL']
if urlsplit(url).hostname != '127.0.0.1':
    raise RuntimeError('Only the disposable loopback Data API is permitted')
secret = os.environ['SW_TEST_JWT_SECRET']
user, other, saved = (os.environ[k] for k in ('SW_TEST_USER', 'SW_TEST_OTHER', 'SW_TEST_SAVED_ID'))
os.environ.clear()
os.environ['PYTHON_DOTENV_DISABLED'] = '1'
os.environ['SUPABASE_URL'] = url
# Required at startup; the local client below replaces the service-role client.
os.environ['SUPABASE_SERVICE_ROLE_KEY'] = 'local-rehearsal-service-role'
# Strong shared secrets go through the same startup checks as a real install.
for name in ('ENGINE_INTERNAL_MCP_SECRET', 'VISIBILITY_WORKER_SECRET', 'SCHEDULER_SECRET'):
    os.environ[name] = secrets.token_hex(32)
# Visibility runs only accept platforms with a provider key; provider calls are synthetic.
os.environ['PERPLEXITY_API_KEY'] = 'synthetic-provider-key'
original_connect = socket.socket.connect
original_resolve = socket.getaddrinfo


def connect(sock, address):
    if not ipaddress.ip_address(address[0]).is_loopback:
        raise AssertionError('External test connection denied')
    return original_connect(sock, address)


def resolve(host, *args, **kwargs):
    if host != '127.0.0.1':
        raise AssertionError('External test DNS denied')
    return original_resolve(host, *args, **kwargs)


socket.socket.connect = connect
socket.getaddrinfo = resolve

import jwt
from fastapi.testclient import TestClient
from postgrest import SyncPostgrestClient
from postgrest.exceptions import APIError
import engine_service as engine

token = jwt.encode({'role': 'service_role'}, secret, algorithm='HS256')
db = SyncPostgrestClient(url, headers={'Authorization': f'Bearer {token}'})
engine._get_supabase_client = lambda: db
engine._init_engine = lambda: None
engine._normalize_url = lambda value: value
engine._build_run_dir = lambda *a, **kw: None
engine._cleanup_old_run_dirs = lambda: None
engine.ENABLE_TOOLBOX_ACTION_ENDPOINTS = True
engine.ENABLE_VISIBILITY_ACTION_ENDPOINTS = True
engine.ENABLE_VISIBILITY_PROBE_WORKER = True
engine.ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT = True
engine.ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT = True
engine.SCHEDULER_BATCH_SIZE = 1
engine.process_url = lambda *a, **kw: {'ssr': {'http_status': 200}}


def analysis(**kwargs):
    return {'url': kwargs['url'], 'status': 'good', 'overall_score': 78, 'overall_band': 'Good',
        'explanation': 'Synthetic analysis', 'ca_result': {'analysis_depth': kwargs['analysis_depth'],
            'scores': {'overall_score': 78}, 'trends': {'trends': []}}}


engine._execute_ci_run = analysis
engine._run_ci_analysis_from_extraction = analysis
engine.query_citations = lambda **kw: {'platform': 'perplexity', 'results': [{
    'prompt': 'Example tools', 'response_text': 'Example provides tools.', 'mentioned': True,
    'citations': ['https://example.test'], 'body_mentions': {'brand_mentioned': True},
    'citation_mentions': {'domain_mentioned': True}}]}
engine.notify_test_result = lambda **kw: (_ for _ in ()).throw(AssertionError('Unexpected notification'))
app = TestClient(engine.app)
internal = {'x-internal-mcp-secret': engine.ENGINE_INTERNAL_MCP_SECRET}
worker = {'x-visibility-worker-secret': engine.VISIBILITY_WORKER_SECRET}


def post(path, payload, headers=internal):
    response = app.post(path, json=payload, headers=headers)
    assert response.status_code == 200, (path, response.status_code, response.text)
    return response.json()


def balance():
    return sum(Decimal(str(r['remaining_credit_units'])) for r in db.table('credit_grants').select('*').eq('user_id', user).execute().data)


before = balance()
payload = {'user_id': user, 'url': 'https://example.test', 'analysis_depth': 'score', 'idempotency_key': str(uuid4())}
created = post('/v1/internal/mcp/content-intelligence/runs', payload)['content_run']
run_id = created['run_id']
assert balance() == before - 3
assert post('/v1/internal/mcp/content-intelligence/runs', payload)['content_run']['run_id'] == run_id
assert balance() == before - 3
processed = post('/v1/internal/content-intelligence/runs/process', {'worker_id': 'smoke', 'limit': 1}, worker)
assert processed['completed_run_ids'] == [run_id]
status_path = f'/v1/internal/mcp/content-intelligence/runs/{run_id}/status'
finished = post(status_path, {'user_id': user})
assert finished['status'] == 'completed' and Decimal(str(finished['settled_credits'])) == 3
assert app.post(status_path, json={'user_id': other}, headers=internal).status_code == 404

# Saved-test queue uses the actual production status constraint: running with
# no started_at means waiting, not a synthetic queued status.
created = post('/v1/internal/mcp/content-intelligence/runs', {
    'user_id': user, 'test_id': saved, 'analysis_depth': 'score', 'idempotency_key': str(uuid4())})['content_run']
saved_run = created['run_id']
processed = post('/v1/internal/content-intelligence/runs/process', {'worker_id': 'smoke', 'limit': 1}, worker)
assert processed['completed_run_ids'] == [saved_run]
stored = db.table('runs').select('*').eq('id', saved_run).single().execute().data
assert stored['status'] == 'good' and stored['ca_result']['mcp']['billing']['status'] == 'settled'
assert balance() == before - 6

visibility = post('/v1/internal/mcp/visibility/runs', {'user_id': user, 'url': 'https://example.test',
    'target_entity': 'Example', 'prompts': ['Example tools'], 'platforms': ['perplexity'], 'idempotency_key': str(uuid4())})['visibility_run']
vis_id = visibility['run_id']
post('/v1/internal/visibility/probes/process', {'worker_id': 'smoke', 'limit': 1}, worker)
finished = post(f'/v1/internal/mcp/visibility/runs/{vis_id}/status', {'user_id': user})
assert finished['status'] == 'completed' and Decimal(str(finished['settled_credits'])) == 1
assert balance() == before - 7
assert app.post(f'/v1/internal/mcp/visibility/runs/{vis_id}/status', json={'user_id': other}, headers=internal).status_code == 404

scheduled_id = str(uuid4())
db.table('tests').insert({'id': scheduled_id, 'user_id': user, 'name': 'Synthetic scheduled CI',
    'url': 'https://example.test', 'test_type': 'content_intelligence', 'schedule': 'daily', 'notify': False}).execute()
tick = post('/v1/scheduler/tick', {}, {'x-scheduler-secret': engine.SCHEDULER_SECRET})
assert tick['results'][0]['status'] == 'good', tick
assert balance() == before - 10
assert post('/v1/scheduler/tick', {}, {'x-scheduler-secret': engine.SCHEDULER_SECRET})['tests_run'] == 0
assert balance() == before - 10
assert not db.table('usage_events').select('id').eq('user_id', user).eq('status', 'reserved').execute().data

# Actual Data API JWT verification and RLS, not mocked account filtering.
for owner, expected in [(other, 0), (user, 2)]:
    user_token = jwt.encode({'role': 'authenticated', 'sub': owner}, secret, algorithm='HS256')
    with SyncPostgrestClient(url, headers={'Authorization': f'Bearer {user_token}'}) as browser_db:
        assert len(browser_db.table('tests').select('id').execute().data) == expected
        assert bool(browser_db.table('runs').select('id').execute().data) == bool(expected)
        for table in ('scheduled_test_claims', 'credit_settlement_jobs', 'credit_grants'):
            try:
                browser_db.table(table).select('*').execute()
            except APIError as exc:
                assert exc.code == '42501'
            else:
                raise AssertionError(f'Browser could read {table}')
        if owner == other:
            guarded_id = str(uuid4())
            browser_db.table('tests').insert({'id': guarded_id, 'user_id': other, 'name': 'Synthetic guard',
                'url': 'https://example.test', 'test_type': 'content_intelligence', 'schedule': 'daily'}).execute()
            claim = db.rpc('claim_due_scheduled_test', {}).execute().data
            assert claim['id'] == guarded_id
            db.rpc('start_scheduled_test_claim', {'p_test_id': guarded_id, 'p_claim_token': claim['_schedule_claim']}).execute()
            try:
                browser_db.table('tests').delete().eq('id', guarded_id).execute()
            except APIError as exc:
                assert exc.code == '55000'
            else:
                raise AssertionError('Active scheduled test was deleted')
            db.rpc('complete_scheduled_test_claim', {'p_test_id': guarded_id, 'p_claim_token': claim['_schedule_claim'],
                'p_run': {'status': 'fail', 'url': 'https://example.test'}, 'p_usage_month': '2026-09', 'p_settled_credits': 0}).execute()
            browser_db.table('tests').delete().eq('id', guarded_id).execute()
db.aclose()
print('PASS: real engine -> REST SDK -> PostgREST -> migrated SQL: direct CI, saved CI, Visibility, scheduler, replay and exact credits')
print('PASS: Data API verifies separate user JWTs, result isolation, private-table denial and active-run deletion protection')
