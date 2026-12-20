-- READ ONLY. Run in the Supabase SQL editor (or psql) against the project you are about to change. It changes nothing and
-- returns no patient data: only rule names, privileges, function names and row COUNTS.
-- Read the answer together with docs/PHASE12_APPLY_PLAN.md. Copy the single result cell into a file if you want me to read it.
with protected(t) as (values ('workflows'), ('agent_event_log'), ('audit_events'), ('symptom_assessments'),
                             ('chat_messages'), ('actions'), ('alerts'))
select jsonb_pretty(jsonb_build_object(
  'database', current_database(),
  'phase12_present_policies', (select coalesce(jsonb_agg(tablename || ':' || policyname order by 1), '[]')
        from pg_policies where schemaname = 'public' and policyname in ('actions_update_clinician', 'alerts_update_clinician')),
  'write_policies_on_protected_tables', (select coalesce(jsonb_agg(jsonb_build_object('table', tablename, 'policy', policyname,
        'cmd', cmd, 'roles', roles::text) order by tablename, policyname), '[]')
        from pg_policies where schemaname = 'public' and tablename in (select t from protected)
        and cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL')),
  'direct_write_privileges_for_signed_in_users', (select coalesce(jsonb_agg(jsonb_build_object('table', table_name,
        'role', grantee, 'privilege', privilege_type) order by table_name, grantee, privilege_type), '[]')
        from information_schema.table_privileges
        where table_schema = 'public' and table_name in (select t from protected) and grantee in ('anon', 'authenticated')
        and privilege_type in ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')),
  'public_tables_without_rls', (select coalesce(jsonb_agg(c.relname order by c.relname), '[]')
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind = 'r' and not c.relrowsecurity),
  'functions_present', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]') from pg_proc p
        join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'public' and p.proname in ('can_access', 'is_treating_clinician', 'stamp_actor_id', 'persist_workflow_atomic')),
  'signed_in_users_may_run_persist_workflow_atomic', (select case when exists (select 1 from pg_proc p join pg_namespace n
        on n.oid = p.pronamespace where n.nspname = 'public' and p.proname = 'persist_workflow_atomic')
        then has_function_privilege('authenticated', 'public.persist_workflow_atomic(jsonb)', 'execute') end),
  'row_counts', jsonb_build_object(
        'patients', (select count(*) from public.patients),
        'workflows', (select count(*) from public.workflows),
        'actions', (select count(*) from public.actions),
        'alerts', (select count(*) from public.alerts),
        'profiles', (select count(*) from public.profiles))
)) as preflight;
