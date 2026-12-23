"""The real admin command, API handlers and database, with synthetic providers.

Started only by the database harness (tests/db/backend-lifecycle.mjs) when SW_TEST_PYTHON
is set, never by pytest. DATABASE_URL is a new, empty database on this machine. DNS and
connections to other machines are denied before the application is imported.
"""
import contextlib
import io
import ipaddress
import os
import re
import secrets
import socket
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import uuid4

url = os.environ['DATABASE_URL']
if urlsplit(url).hostname != '127.0.0.1':
    raise RuntimeError('Only the disposable local database is permitted')
os.environ.clear()
os.environ['PYTHON_DOTENV_DISABLED'] = '1'
os.environ['DATABASE_URL'] = url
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

from fastapi.testclient import TestClient

import engine_service as engine
import manage


def replace(name, value):
    getattr(engine, name)  # it still has to exist
    setattr(engine, name, value)


def analysis(**kwargs):
    return {'url': kwargs['url'], 'status': 'good', 'overall_score': 78, 'overall_band': 'Good',
        'explanation': 'Synthetic analysis', 'ca_result': {'analysis_depth': kwargs['analysis_depth'],
            'scores': {'overall_score': 78}, 'trends': {'trends': []}}}


replace('_normalize_url', lambda value: value)
replace('_build_run_dir', lambda *a, **kw: None)
replace('_cleanup_old_run_dirs', lambda: None)
replace('SCHEDULER_BATCH_SIZE', 1)
replace('process_url', lambda *a, **kw: {'ssr': {'http_status': 200}})
replace('_execute_ci_run', analysis)
replace('_run_ci_analysis_from_extraction', analysis)
replace('query_citations', lambda **kw: {'platform': 'perplexity', 'results': [{
    'prompt': 'Example tools', 'response_text': 'Example provides tools.', 'mentioned': True,
    'citations': ['https://example.test'], 'body_mentions': {'brand_mentioned': True},
    'citation_mentions': {'domain_mentioned': True}}]})
replace('notify_test_result', lambda **kw: (_ for _ in ()).throw(AssertionError('Unexpected notification')))


def admin(*arguments):
    """Run manage.py and return what it printed."""

    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        assert manage.main(arguments) == 0, arguments
    return printed.getvalue()


def new_key(printed):
    return {'authorization': f"Bearer {re.search(r'sw_api_live_[A-Za-z0-9_-]+', printed)[0]}"}


# The first start, as the README describes it.
owner = new_key(admin('setup', '--email', 'owner@example.test'))
admin('accounts', 'create', '--email', 'other@example.test')
other = new_key(admin('keys', 'create', '--account', 'other@example.test'))
db = engine.get_database()
user, stranger = (db.table('profiles').select('id').eq('email', f'{name}@example.test').single().execute().data['id'] for name in ('owner', 'other'))
app = TestClient(engine.app)
internal = {'x-internal-mcp-secret': engine.ENGINE_INTERNAL_MCP_SECRET}
worker = {'x-visibility-worker-secret': engine.VISIBILITY_WORKER_SECRET}
scheduler = {'x-scheduler-secret': engine.SCHEDULER_SECRET}


def call(method, path, headers, payload=None, status=200):
    response = app.request(method, path, json=payload, headers=headers)
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()


def post(path, payload, headers=internal, status=200):
    return call('POST', path, headers, payload, status)


def balance():
    usage = call('GET', '/v1/usage', owner)
    return Decimal(usage['credits']['available_credit_units'])


def process_content():
    return post('/v1/internal/content-intelligence/runs/process', {'worker_id': 'smoke', 'limit': 1}, worker)['completed_run_ids']


def queue_content(**fields):
    return post('/v1/internal/mcp/content-intelligence/runs',
        {'user_id': user, 'analysis_depth': 'score', 'idempotency_key': str(uuid4()), **fields})['content_run']['run_id']


def queue_visibility(account=None, status=200, **fields):
    return post('/v1/internal/mcp/visibility/runs', {'user_id': account or user, 'url': 'https://example.test',
        'target_entity': 'Example', 'prompts': ['Example tools'], 'platforms': ['perplexity'], **fields}, status=status)


def save_test(headers=owner, **fields):
    return call('POST', '/v1/tests', headers, {'name': 'Synthetic test', 'url': 'https://example.test',
        'test_type': 'content_intelligence', 'notify': False, **fields}, 201)['test']['id']


before = balance()
assert before == 1_000_000
replayed = {'url': 'https://example.test', 'idempotency_key': str(uuid4())}
run_id = queue_content(**replayed)
assert balance() == before - 3
assert queue_content(**replayed) == run_id
assert balance() == before - 3
assert process_content() == [run_id]
status_path = f'/v1/internal/mcp/content-intelligence/runs/{run_id}/status'
finished = post(status_path, {'user_id': user})
assert finished['status'] == 'completed' and Decimal(str(finished['settled_credits'])) == 3
post(status_path, {'user_id': stranger}, status=404)
assert call('GET', f'/v1/content-intelligence/runs/{run_id}', owner)['status'] == 'completed'
call('GET', f'/v1/content-intelligence/runs/{run_id}', other, status=404)

# A run of a saved test waits as "running" without a start time.
saved = save_test()
saved_run = queue_content(test_id=saved)
assert process_content() == [saved_run]
stored = db.table('runs').select('*').eq('id', saved_run).single().execute().data
assert stored['status'] == 'good' and stored['ca_result']['mcp']['billing']['status'] == 'settled'
assert call('GET', f'/v1/tests/{saved}/runs/{saved_run}', owner)['run']['overall_score'] == 78
assert balance() == before - 6

vis_id = queue_visibility(idempotency_key=str(uuid4()))['visibility_run']['run_id']
post('/v1/internal/visibility/probes/process', {'worker_id': 'smoke', 'limit': 1}, worker)
finished = post(f'/v1/internal/mcp/visibility/runs/{vis_id}/status', {'user_id': user})
assert finished['status'] == 'completed' and Decimal(str(finished['settled_credits'])) == 1
assert balance() == before - 7
post(f'/v1/internal/mcp/visibility/runs/{vis_id}/status', {'user_id': stranger}, status=404)

scheduled = save_test(schedule='daily')
tick = post('/v1/scheduler/tick', {}, scheduler)
assert tick['results'][0]['status'] == 'good', tick
assert balance() == before - 10
assert post('/v1/scheduler/tick', {}, scheduler)['tests_run'] == 0
assert balance() == before - 10
assert not db.table('usage_events').select('id').eq('user_id', user).eq('status', 'reserved').execute().data
print('PASS: manage.py setup -> API key -> engine -> PostgreSQL: direct CI, saved CI, Visibility, scheduler, replay and exact credits')

# Another account sees and changes nothing of it.
assert call('GET', '/v1/tests', other)['tests'] == []
for method, path in [('GET', f'/v1/tests/{saved}'), ('GET', f'/v1/tests/{saved}/runs'), ('DELETE', f'/v1/tests/{saved}'),
        ('GET', f'/v1/tests/{saved}/runs/{saved_run}'), ('GET', f'/v1/visibility/runs/{vis_id}')]:
    call(method, path, other, status=404)
call('PATCH', f'/v1/tests/{saved}', other, {'name': 'Taken'}, 404)
assert len(call('GET', '/v1/tests', owner)['tests']) == 2

# Deleting: a waiting run goes with its test and gives its credits back, a started one keeps it.
queue_content(test_id=saved)
assert balance() == before - 13
assert call('DELETE', f'/v1/tests/{saved}', owner)['deleted'] is True
assert process_content() == []
assert balance() == before - 10
busy = save_test()
busy_run = queue_content(test_id=busy)
claim = db.rpc('claim_saved_content_run', {'p_worker_id': 'smoke'}).execute().data
assert claim['id'] == busy_run
assert call('DELETE', f'/v1/tests/{busy}', owner, status=409)['detail']['reason'] == 'test_running'
assert call('GET', f'/v1/tests/{busy}', owner)['test']['id'] == busy

# A suspended account is refused and its work waits. A revoked key stays off.
waiting = queue_content(url='https://example.test')
admin('accounts', 'update', '--account', 'owner@example.test', '--suspend')
call('GET', '/v1/tests', owner, status=403)
assert process_content() == []
admin('accounts', 'update', '--account', 'owner@example.test', '--activate')
assert process_content() == [waiting]
assert balance() == before - 16, 'Three for the finished run, three still reserved for the started one'


def at_first(name, answer):
    """The next call of an engine function gives this answer, as if a parallel request changed the data after it."""

    original = getattr(engine, name)

    def once(*args, **kwargs):
        setattr(engine, name, original)
        return answer
    setattr(engine, name, once)


# One idempotency key can start one run of every kind, and parallel requests with it start one.
shared, page = {'idempotency_key': str(uuid4())}, {'url': 'https://example.test'}
start = balance()
runs = [queue_content(**page, **shared), queue_content(test_id=busy, **shared), queue_visibility(**shared)['visibility_run']['run_id']]
assert len(set(runs)) == 3 and balance() == start - 7
at_first('_find_existing_standalone_content_run', None)
again = [queue_content(**page, **shared)]
at_first('_find_existing_content_run_by_idempotency', None)
again.append(queue_content(test_id=busy, **shared))
at_first('_find_existing_visibility_run', None)
again.append(queue_visibility(**shared)['visibility_run']['run_id'])
assert again == runs
engine._reconcile_credit_settlements(db)
assert balance() == start - 7

# Two requests that both saw enough credits: the second one is refused like any other without credits.
admin('accounts', 'create', '--email', 'poor@example.test', '--credits', '0.5')
poor = db.table('profiles').select('id').eq('email', 'poor@example.test').single().execute().data['id']
poor_test = save_test(new_key(admin('keys', 'create', '--account', 'poor@example.test')))
for send in (
    lambda: post('/v1/internal/mcp/content-intelligence/runs', {'user_id': poor, 'analysis_depth': 'score', **page}, status=402),
    lambda: post('/v1/internal/mcp/content-intelligence/runs', {'user_id': poor, 'analysis_depth': 'score', 'test_id': poor_test}, status=402),
    lambda: queue_visibility(poor, status=402),
):
    at_first('_get_available_credit_units', Decimal(100))
    detail = send()['detail']
    assert 'insufficient_credits' in (detail.get('error'), detail.get('reason')), detail
assert db.table('usage_events').select('id').eq('user_id', poor).execute().data == []
print('PASS: one run per idempotency key and kind, also for parallel requests, and 402 when the credits just ran out')

key_id = db.table('api_keys').select('id').eq('user_id', stranger).single().execute().data['id']
admin('keys', 'revoke', key_id)
assert 'revoked' in call('GET', '/v1/tests', other, status=403)['detail']
db.close()
print('PASS: accounts are separate, running tests are not deleted, waiting runs give credits back, suspended accounts wait')
