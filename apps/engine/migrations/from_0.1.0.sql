-- Copies the data of Sleepwalker 0.1.0 into the tables of 0.2.0.
--
-- 0.1.0 kept its tables in the schema public of a Supabase project. To keep the data:
--   1. Stop 0.1.0.
--   2. Set DATABASE_URL to the database of that project and run `python manage.py migrate`,
--      which creates the new tables in the schema sleepwalker.
--   3. Run this file once, instead of `python manage.py setup`: in the SQL editor of
--      Supabase, or with psql "$DATABASE_URL" -f migrations/from_0.1.0.sql
--
-- It copies accounts, saved tests, results, credits, API keys and MCP tokens. If a row does
-- not fit, it stops and copies nothing. The old tables stay as they are. `manage.py migrate`
-- skips this file, because its name does not start with a number.

DO $$
DECLARE
  item record;
BEGIN
  -- Stop, rather than copy only the rows that a policy lets this role see.
  PERFORM set_config('row_security', 'off', true);

  IF EXISTS (SELECT 1 FROM sleepwalker.profiles) THEN
    RAISE EXCEPTION 'The new tables already have accounts. Nothing was copied.';
  END IF;

  -- Some tables refer to each other, so the references are checked after the last one.
  FOR item IN
    SELECT conrelid::regclass AS table_name, conname FROM pg_constraint
     WHERE connamespace = 'sleepwalker'::regnamespace AND contype = 'f'
  LOOP
    EXECUTE format('ALTER TABLE %s ALTER CONSTRAINT %I DEFERRABLE INITIALLY DEFERRED', item.table_name, item.conname);
  END LOOP;
  -- The limit is for new tests.
  ALTER TABLE sleepwalker.tests DISABLE TRIGGER enforce_saved_test_limit;

  UPDATE sleepwalker.instance_settings
     SET starting_credits = old.signup_credit_grant, max_tests_per_user = old.max_tests_per_user
    FROM public.instance_settings old;

  -- Every other table that both versions have, with the columns that both have.
  FOR item IN
    SELECT new.relname AS table_name, string_agg(quote_ident(new_column.attname), ', ') AS columns
      FROM pg_class new
      JOIN pg_class old ON old.relname = new.relname
       AND old.relnamespace = 'public'::regnamespace AND old.relkind = 'r'
      JOIN pg_attribute new_column ON new_column.attrelid = new.oid
       AND new_column.attnum > 0 AND NOT new_column.attisdropped
      JOIN pg_attribute old_column ON old_column.attrelid = old.oid
       AND old_column.attname = new_column.attname AND NOT old_column.attisdropped
     WHERE new.relnamespace = 'sleepwalker'::regnamespace AND new.relkind = 'r'
       AND new.relname NOT IN ('instance_settings', 'schema_migrations')
     GROUP BY new.relname
  LOOP
    EXECUTE format('INSERT INTO sleepwalker.%1$I (%2$s) SELECT %2$s FROM public.%1$I', item.table_name, item.columns);
  END LOOP;

  -- An app must not approve other apps. 0.2.0 knows the tokens of apps by their prefix,
  -- which old ones do not have. They all expire, so every token that does is revoked:
  -- connect these apps again, or create a new token.
  UPDATE sleepwalker.mcp_tokens SET status = 'revoked', revoked_at = now()
   WHERE status = 'active' AND expires_at IS NOT NULL;

  SET CONSTRAINTS ALL IMMEDIATE;
  FOR item IN
    SELECT conrelid::regclass AS table_name, conname FROM pg_constraint
     WHERE connamespace = 'sleepwalker'::regnamespace AND contype = 'f'
  LOOP
    EXECUTE format('ALTER TABLE %s ALTER CONSTRAINT %I NOT DEFERRABLE', item.table_name, item.conname);
  END LOOP;
  ALTER TABLE sleepwalker.tests ENABLE TRIGGER enforce_saved_test_limit;
END $$;

SELECT (SELECT count(*) FROM sleepwalker.profiles) AS accounts,
       (SELECT count(*) FROM sleepwalker.tests) AS saved_tests,
       (SELECT count(*) FROM sleepwalker.runs) AS results;
