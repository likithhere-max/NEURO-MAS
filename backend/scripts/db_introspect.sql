-- READ ONLY. Describes the public schema as one JSON value. Run it in the Supabase SQL editor, copy the single result
-- cell into a file (live_schema.json), then:  python scripts/check_schema.py --live live_schema.json
select jsonb_build_object(
  'tables', (select coalesce(jsonb_object_agg(c.relname, jsonb_build_object(
        'rls', c.relrowsecurity,
        'columns', (select jsonb_object_agg(a.attname, format_type(a.atttypid, a.atttypmod)
                           || case when a.attnotnull then ' not null' else '' end)
                    from pg_attribute a where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped))), '{}')
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = 'public' and c.relkind = 'r'),
  'indexes', (select coalesce(jsonb_object_agg(tablename || ':' || regexp_replace(indexdef, '^.* USING ', '')
                     || case when indexdef like 'CREATE UNIQUE%' then ' unique' else '' end, indexname), '{}')
      from pg_indexes where schemaname = 'public'),
  'constraints', (select coalesce(jsonb_object_agg(c.relname || ':' || pg_get_constraintdef(k.oid), k.conname), '{}')
      from pg_constraint k join pg_class c on c.oid = k.conrelid join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = 'public' and k.contype in ('p', 'f', 'u', 'c')),
  'policies', (select coalesce(jsonb_object_agg(tablename || ':' || policyname, jsonb_build_object(
        'cmd', cmd, 'roles', roles::text, 'using', coalesce(qual, ''), 'check', coalesce(with_check, ''))), '{}')
      from pg_policies where schemaname = 'public'),
  'functions', (select coalesce(jsonb_object_agg(p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')',
                       case when p.prosecdef then 'security definer' else 'security invoker' end), '{}')
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
      where n.nspname = 'public' and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e'))
) as schema;
