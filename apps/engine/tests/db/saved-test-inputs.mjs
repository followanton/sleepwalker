// The engine checks the fields of a saved test before it stores them. The database checks
// them again, so that a row changed with SQL cannot start more work than one test may.
import assert from 'node:assert/strict';
import { createSavedTest, createUser } from './helpers.mjs';

const prompts = (count, length = 20) => Array.from({ length: count }, (_, n) => `${n} `.padEnd(length, 'p'));
const names = (count, length = 10) => Array.from({ length: count }, (_, n) => `${n} `.padEnd(length, 'c'));

export async function testSavedTestInputs(admin) {
  const owner = await createUser(admin);
  const insert = fields => admin.query(`INSERT INTO tests (user_id, name, url, test_type, prompts, competitors)
    VALUES ($1, 'Inputs', 'https://example.test', 'ai_citations', $2::jsonb, $3::text[]) RETURNING id`,
  [owner, fields.prompts === undefined ? null : JSON.stringify(fields.prompts), fields.competitors ?? null]);
  const rejects = (fields, detail) => assert.rejects(insert(fields), error => {
    assert.equal(error.message, 'saved test is not valid');
    assert.equal(error.code, '22023');
    assert.equal(error.detail, detail);
    return true;
  }, detail);

  await rejects({ prompts: prompts(101) }, 'A saved test can have at most 100 prompts.');
  await rejects({ prompts: ['fine', 'x'.repeat(501)] }, 'Each prompt can be at most 500 characters long.');
  await rejects({ prompts: { first: 'not a list' } }, 'Prompts must be a list of text.');
  await rejects({ prompts: 'one prompt' }, 'Prompts must be a list of text.');
  await rejects({ prompts: ['fine', 42] }, 'Prompts must be a list of text.');
  await rejects({ prompts: ['fine', null] }, 'Prompts must be a list of text.');
  await rejects({ competitors: names(11) }, 'A saved test can track at most 10 competitors.');
  await rejects({ competitors: ['Acme', 'x'.repeat(201)] }, 'Each competitor name can be at most 200 characters long.');
  await rejects({ competitors: ['Acme', null] }, 'Competitors must be a list of names.');
  await assert.rejects(admin.query(`INSERT INTO tests (user_id, name, url, test_type, competitors)
    VALUES ($1, 'Inputs', 'https://example.test', 'ai_citations', '{{a,b},{c,d}}'::text[])`, [owner]), /saved test is not valid/);

  const largest = (await insert({ prompts: prompts(100, 500), competitors: names(10, 200) })).rows[0].id;
  const empty = (await insert({ prompts: [], competitors: [] })).rows[0].id;
  assert.ok(largest && empty, 'The largest allowed lists and empty lists are accepted');
  await assert.rejects(admin.query('UPDATE tests SET prompts = $1::jsonb WHERE id = $2',
    [JSON.stringify(prompts(101)), largest]), /saved test is not valid/);
  await assert.rejects(admin.query('UPDATE tests SET competitors = $1::text[] WHERE id = $2',
    [names(11), largest]), /saved test is not valid/);
  assert.equal((await admin.query(`UPDATE tests SET name = 'Renamed' WHERE id = $1`, [largest])).rowCount, 1,
    'Changing other columns of a valid test still works');
  const stored = (await admin.query(`SELECT jsonb_array_length(prompts) AS prompts, cardinality(competitors) AS competitors
    FROM tests WHERE user_id = $1 ORDER BY jsonb_array_length(prompts) DESC`, [owner])).rows;
  assert.deepEqual(stored, [{ prompts: 100, competitors: 10 }, { prompts: 0, competitors: 0 }]);
  console.log('PASS: prompts and competitors of a saved test stay within the action limits on insert and update');

  for (const [fields, constraint] of [
    [{ name: '' }, 'tests_name_check'], [{ name: 'x'.repeat(201) }, 'tests_name_check'],
    [{ url: '' }, 'tests_url_check'], [{ url: `https://example.test/${'x'.repeat(2048)}` }, 'tests_url_check'],
    [{ test_type: 'technical_monitoring' }, 'tests_test_type_check'], [{ schedule: 'hourly' }, 'tests_schedule_check'],
    [{ alert_threshold: 101 }, 'tests_alert_threshold_check'], [{ alert_threshold: -1 }, 'tests_alert_threshold_check'],
    [{ brand_name: 'x'.repeat(201) }, 'tests_brand_name_check'], [{ status: 'unknown' }, 'tests_status_check'],
  ]) {
    await assert.rejects(createSavedTest(admin, owner, fields), error => {
      assert.equal(error.code, '23514');
      assert.equal(error.constraint, constraint);
      return true;
    }, JSON.stringify(fields).slice(0, 60));
  }
  await assert.rejects(createSavedTest(admin, owner, { test_type: null }), { code: '23502' });
  await createSavedTest(admin, owner, { name: 'x'.repeat(200), brand_name: 'x'.repeat(200), alert_threshold: 100, schedule: 'weekly' });
  await admin.query('DELETE FROM tests WHERE user_id = $1', [owner]);
  console.log('PASS: names, addresses, types, schedules and thresholds of saved tests are checked');
}
