-- ORDER MATTERS: run this AFTER migration_phase9_access_hardening.sql. Re-running phase 9 alone re-creates the patient write policies,
-- so if phase 9 is ever re-run, run this file again straight after it (it is safe to repeat).
-- Server-controlled results: a signed-in patient (or clinician) can no longer write the tables that hold an assessment's
-- result, the agent log, the audit log, actions, alerts or the assistant's replies by calling the database API directly.
-- Only the server (service role key) writes them, after it has proven the caller's access to the patient with the
-- caller's own login. Reading and the clinician-only approval/acknowledgement updates are unchanged.
--
-- NOT EXECUTED on any live project. Apply to a TEST project first (docs/SUPABASE_PRODUCTION_CHECKLIST.md).
-- ORDER: deploy the backend that sets SERVER_CONTROLLED_RESULTS (the production default) BEFORE applying this. A backend
-- from before this change writes with the user's login and would be refused by the rules below.
-- Needs schema + every earlier migration. Safe to run more than once. Deletes no data.
-- Rollback: rollback_phase12_server_controlled_results.sql
begin;

-- 1. Every existing INSERT / UPDATE / DELETE / ALL policy on the protected tables is removed (whatever it was called in
--    the live project), then the read policies are made sure of. The two clinician-only updates are recreated below.
do $$
declare t text; r record;
begin
    foreach t in array array['workflows', 'agent_event_log', 'audit_events', 'symptom_assessments', 'chat_messages',
                             'actions', 'alerts'] loop
        for r in select policyname from pg_policies
                 where schemaname = 'public' and tablename = t and cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL') loop
            execute format('drop policy %I on public.%I', r.policyname, t);
        end loop;
    end loop;
end $$;

-- 2. Belt and braces: even a policy added later by mistake cannot let these roles write.
revoke insert, update, delete, truncate on public.workflows, public.agent_event_log, public.audit_events,
       public.symptom_assessments, public.chat_messages, public.actions, public.alerts from anon, authenticated;
grant update on public.actions, public.alerts to authenticated;          -- clinician-only, by the policies below
grant select on public.workflows, public.agent_event_log, public.audit_events, public.symptom_assessments,
      public.chat_messages, public.actions, public.alerts to authenticated;

-- 3. The only direct updates left: the treating clinician approving an action or acknowledging an alert.
create policy actions_update_clinician on public.actions for update
    using (public.is_treating_clinician(patient_id)) with check (public.is_treating_clinician(patient_id));
create policy alerts_update_clinician on public.alerts for update
    using (public.is_treating_clinician(patient_id)) with check (public.is_treating_clinician(patient_id));

-- 4. The audit log keeps recording who acted. When the server writes (service role) it supplies actor_id itself; a
--    request made with an end user's login can still never choose it.
create or replace function public.stamp_actor_id() returns trigger language plpgsql as $$
begin
    if current_user in ('authenticated', 'anon') then
        new.actor_id := auth.uid();
    end if;
    return new;
end $$;

-- 5. The all-or-nothing save function is for the server only.
do $$
begin
    if exists (select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
               where n.nspname = 'public' and p.proname = 'persist_workflow_atomic') then
        revoke execute on function public.persist_workflow_atomic(jsonb) from public, anon, authenticated;
        if exists (select 1 from pg_roles where rolname = 'service_role') then        -- always true on Supabase
            grant execute on function public.persist_workflow_atomic(jsonb) to service_role;
        end if;
    end if;
end $$;

commit;
