// Saved tests are written straight through the Data API, so the database keeps their
// prompts and competitors within the engine's action limits on insert and on update.
import assert from 'node:assert/strict';
import { asRole, asUser, createUser } from './helpers.mjs';

const prompts = (count, length = 20) => Array.from({ length: count }, (_, n) => `${n} `.padEnd(length, 'p'));
const names = (count, length = 10) => Array.from({ length: count }, (_, n) => `${n} `.padEnd(length, 'c'));

export async function testSavedTestInputs(admin) {
  const owner = await createUser(admin, { confirmed: true });
  const insert = (fields, client = admin) => client.query(`INSERT INTO tests
      (user_id, name, url, test_type, prompts, competitors)
    VALUES ($1, 'Inputs', 'https://example.test', 'ai_citations', $2::jsonb, $3::text[]) RETURNING id`,
  [owner, fields.prompts === undefined ? null : JSON.stringify(fields.prompts), fields.competitors ?? null]);
  const rejects = async (fields, detail, client = admin) => {
    await assert.rejects(insert(fields, client), error => {
      assert.equal(error.message, 'saved test is not valid');
      assert.equal(error.code, '22023');
      assert.equal(error.detail, detail);
      return true;
    }, detail);
  };

  await asUser(admin, owner, async () => {
    await rejects({ prompts: prompts(101) }, 'A saved test can have at most 100 prompts.');
    await rejects({ prompts: ['fine', 'x'.repeat(501)] }, 'Each prompt can be at most 500 characters long.');
    await rejects({ prompts: { first: 'not a list' } }, 'Prompts must be a list of text.');
    await rejects({ prompts: 'one prompt' }, 'Prompts must be a list of text.');
    await rejects({ prompts: ['fine', 42] }, 'Prompts must be a list of text.');
    await rejects({ prompts: ['fine', null] }, 'Prompts must be a list of text.');
    await rejects({ competitors: names(11) }, 'A saved test can track at most 10 competitors.');
    await rejects({ competitors: ['Acme', 'x'.repeat(201)] }, 'Each competitor name can be at most 200 characters long.');
    await rejects({ competitors: ['Acme', null] }, 'Competitors must be a list of names.');
    await assert.rejects(admin.query(`INSERT INTO tests (user_id, name, url, competitors)
      VALUES ($1, 'Inputs', 'https://example.test', '{{a,b},{c,d}}'::text[])`, [owner]), /saved test is not valid/);

    const largest = (await insert({ prompts: prompts(100, 500), competitors: names(10, 200) })).rows[0].id;
    const empty = (await insert({ prompts: [], competitors: [] })).rows[0].id;
    assert.ok(largest && empty, 'The largest allowed lists and empty lists are accepted');

    // Updates through the Data API are checked the same way.
    await assert.rejects(admin.query('UPDATE tests SET prompts = $1::jsonb WHERE id = $2',
      [JSON.stringify(prompts(101)), largest]), /saved test is not valid/);
    await assert.rejects(admin.query('UPDATE tests SET competitors = $1::text[] WHERE id = $2',
      [names(11), largest]), /saved test is not valid/);
    assert.equal((await admin.query(`UPDATE tests SET name = 'Renamed' WHERE id = $1`, [largest])).rowCount, 1,
      'Changing other columns of a valid test still works');
  });

  // The service role and database administrators get the same checks.
  await asRole(admin, 'service_role', () => rejects({ prompts: prompts(101) }, 'A saved test can have at most 100 prompts.'));
  await rejects({ competitors: names(11) }, 'A saved test can track at most 10 competitors.');
  const stored = (await admin.query(`SELECT jsonb_array_length(prompts) AS prompts, cardinality(competitors) AS competitors
    FROM tests WHERE user_id = $1 ORDER BY jsonb_array_length(prompts) DESC`, [owner])).rows;
  assert.deepEqual(stored, [{ prompts: 100, competitors: 10 }, { prompts: 0, competitors: 0 }]);
  await admin.query('DELETE FROM tests WHERE user_id = $1', [owner]);
  console.log('PASS: saved test prompts and competitors stay within the action limits on insert and update, for every role');
}
