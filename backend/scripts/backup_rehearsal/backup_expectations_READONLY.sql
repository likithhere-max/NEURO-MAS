-- READ-ONLY. Records what a complete backup of THIS project must contain, so analyze_dump.py can check the dump against it.
-- Run it immediately before the backup, in the same project as the backup (SQL Editor > New query > Run), and save the
-- single JSON result as backup-expectations.json in the backup folder. It returns counts and object names only: no rows,
-- no e-mail addresses, no password hashes, no secrets.
-- On production (neuro-mas) running it needs the owner's approval, like any production query.
begin read only;
select jsonb_build_object(
  'project_database', current_database(),
  'captured_at', now(),
  'row_counts', (
     select jsonb_object_agg(t, (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from %s', t), false, true, '')))[1]::text::bigint)
     from (select format('%I.%I', schemaname, tablename) t
             from pg_tables
            where schemaname = 'public'
           union all select 'auth.users' union all select 'auth.identities'
           union all select 'storage.buckets' union all select 'storage.objects') x),
  'public_tables', (select jsonb_agg(tablename order by tablename) from pg_tables where schemaname = 'public'),
  'policy_count', (select count(*) from pg_policies where schemaname = 'public'),
  'public_functions', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]')
                         from pg_proc p join pg_namespace n on n.oid = p.pronamespace
                        where n.nspname = 'public' and p.prokind in ('f', 'p')
                          and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')),
  'extensions', (select jsonb_agg(extname order by extname) from pg_extension)
) as backup_expectations;
rollback;
