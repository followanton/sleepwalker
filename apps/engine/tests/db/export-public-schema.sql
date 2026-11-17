-- Read-only metadata. Save the `schema` JSON value outside the repository.
-- No table contents, credentials, user records or auth tokens are selected.
SELECT jsonb_build_object(
  'tables', (SELECT jsonb_agg(jsonb_build_object('name',c.relname,'rls',c.relrowsecurity,
    'columns',(SELECT string_agg(format('%I %s%s%s',a.attname,format_type(a.atttypid,a.atttypmod),
      CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END,
      CASE WHEN d.oid IS NOT NULL THEN ' DEFAULT '||pg_get_expr(d.adbin,d.adrelid) ELSE '' END), E',\n' ORDER BY a.attnum)
      FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
      WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped)))
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r'),
  'constraints', (SELECT jsonb_agg(jsonb_build_object('table',c.relname,'name',con.conname,
      'type',con.contype,'definition',pg_get_constraintdef(con.oid)))
    FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'),
  'functions', (SELECT jsonb_agg(jsonb_build_object('name',p.proname,'definition',pg_get_functiondef(p.oid)))
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.prokind='f'),
  'policies', (SELECT jsonb_agg(to_jsonb(p)) FROM pg_policies p WHERE schemaname='public'),
  'triggers', (SELECT jsonb_agg(jsonb_build_object('table',c.relname,'definition',pg_get_triggerdef(t.oid)))
    FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND NOT t.tgisinternal),
  'indexes', (SELECT jsonb_agg(to_jsonb(i)) FROM pg_indexes i WHERE schemaname='public'),
  'grants', (SELECT jsonb_agg(to_jsonb(g)) FROM information_schema.role_table_grants g
    WHERE table_schema='public' AND grantee IN ('anon','authenticated','service_role')),
  'column_grants', (SELECT jsonb_agg(to_jsonb(c)) FROM information_schema.role_column_grants c
    WHERE c.table_schema='public' AND c.grantee IN ('anon','authenticated','service_role') AND NOT EXISTS (
      SELECT 1 FROM information_schema.role_table_grants t WHERE t.table_schema=c.table_schema
        AND t.table_name=c.table_name AND t.grantee=c.grantee AND t.privilege_type=c.privilege_type)),
  'function_grants', (SELECT jsonb_agg(jsonb_build_object('signature',p.oid::regprocedure::text,
      'grantee',CASE WHEN acl.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END,
      'privilege',acl.privilege_type))
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
    WHERE n.nspname='public' AND p.prokind='f'
      AND (acl.grantee=0 OR pg_get_userbyid(acl.grantee) IN ('anon','authenticated','service_role')))
) AS schema;
