// Only the role that owns the schema can use it. Another role of the same server gets
// nothing: not by default, not through what "public" gives away, and not for tables and
// functions added later. If it is granted access by mistake, it still sees no rows.
import assert from 'node:assert/strict';
import { createSavedTest, createUser } from './helpers.mjs';

export async function testPermissions(client, outsider) {
  const user = await createUser(client, { credits: 5 });
  await createSavedTest(client, user);
  const names = (await client.query(`SELECT relname AS name FROM pg_class
    WHERE relnamespace = 'sleepwalker'::regnamespace AND relkind = 'r' ORDER BY 1`)).rows.map(row => row.name);
  const functions = (await client.query(`SELECT oid::regprocedure::text AS name, 'sleepwalker.' || proname || '(' ||
      array_to_string(array_fill('NULL'::text, ARRAY[pronargs]), ', ') || ')' AS call
    FROM pg_proc WHERE pronamespace = 'sleepwalker'::regnamespace AND prorettype <> 'trigger'::regtype ORDER BY 1`)).rows;
  // MAINTAIN is new in PostgreSQL 17.
  const { rows: [{ version }] } = await client.query(`SELECT current_setting('server_version_num')::int AS version`);
  const privileges = ['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER',
    ...(version >= 170000 ? ['MAINTAIN'] : [])].join(',');

  await outsider.connect();
  try {
    const nothing = async () => {
      const { rows: [access] } = await client.query(`SELECT
        has_schema_privilege('outsider', 'sleepwalker', 'USAGE,CREATE') AS schema,
        (SELECT count(*)::int FROM pg_class WHERE relnamespace = 'sleepwalker'::regnamespace AND relkind = 'r'
          AND (has_table_privilege('outsider', oid, $1) OR
            has_any_column_privilege('outsider', oid, 'SELECT,INSERT,UPDATE,REFERENCES'))) AS tables,
        (SELECT count(*)::int FROM pg_proc WHERE pronamespace = 'sleepwalker'::regnamespace
          AND proname NOT LIKE 'added_later%' AND has_function_privilege('outsider', oid, 'EXECUTE')) AS functions`, [privileges]);
      assert.deepEqual(access, { schema: false, tables: 0, functions: 0 });
      for (const name of names) {
        await assert.rejects(outsider.query(`SELECT * FROM sleepwalker.${name}`), /permission denied for schema/, name);
      }
      for (const { name, call } of functions) {
        await assert.rejects(outsider.query(`SELECT ${call}`), /permission denied for schema/, name);
      }
    };
    await nothing();
    for (const statement of ['CREATE TABLE sleepwalker.planted (id int)', 'DROP TABLE sleepwalker.tests',
      'ALTER TABLE sleepwalker.tests DISABLE ROW LEVEL SECURITY', 'DROP SCHEMA sleepwalker CASCADE']) {
      await assert.rejects(outsider.query(statement), /permission denied|must be owner/, statement);
    }
    console.log(`PASS: another role can use none of the ${names.length} tables and ${functions.length} callable functions`);

    await client.query(`CREATE TABLE sleepwalker.added_later (note text);
      INSERT INTO sleepwalker.added_later VALUES ('private');
      CREATE FUNCTION sleepwalker.added_later() RETURNS text LANGUAGE sql AS 'SELECT ''private''::text'`);
    await assert.rejects(outsider.query('SELECT * FROM sleepwalker.added_later'), /permission denied for schema/);
    await assert.rejects(outsider.query('SELECT sleepwalker.added_later()'), /permission denied for schema/);
    await client.query('DROP TABLE sleepwalker.added_later; DROP FUNCTION sleepwalker.added_later()');
    console.log('PASS: tables and functions added later are closed to other roles as well');

    await client.query(`GRANT USAGE ON SCHEMA sleepwalker TO outsider;
      GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA sleepwalker TO outsider`);
    for (const name of names) {
      assert.equal((await outsider.query(`SELECT * FROM sleepwalker.${name}`)).rowCount, 0, `${name} shows no rows`);
    }
    await assert.rejects(outsider.query(`INSERT INTO sleepwalker.profiles (email) VALUES ('planted@example.test')`), /row-level security/);
    await assert.rejects(outsider.query(`INSERT INTO sleepwalker.credit_grants (user_id, source, credit_units, remaining_credit_units)
      VALUES ($1, 'admin', 1, 1)`, [user]), /row-level security/);
    assert.equal((await outsider.query(`UPDATE sleepwalker.profiles SET email = 'taken@example.test'`)).rowCount, 0);
    assert.equal((await outsider.query('DELETE FROM sleepwalker.profiles')).rowCount, 0);
    for (const { name, call } of functions) {
      await assert.rejects(outsider.query(`SELECT ${call}`), /permission denied for function/, name);
    }
    await client.query(`REVOKE ALL ON ALL TABLES IN SCHEMA sleepwalker FROM outsider;
      REVOKE ALL ON SCHEMA sleepwalker FROM outsider`);
    await nothing();
    assert.equal((await client.query('SELECT count(*)::int AS n FROM tests WHERE user_id = $1', [user])).rows[0].n, 1);
    console.log('PASS: a role that is granted the tables by mistake sees no rows and can change none');
  } finally {
    await outsider.end();
  }
}
