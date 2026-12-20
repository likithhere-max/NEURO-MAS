-- LIVE BASELINE ALIGNMENT -- NOT EXECUTED on any live project. Needs explicit approval. Take a backup first (docs/PHASE12_APPLY_PLAN.md).
--
-- Why this file exists: the project `neuro-mas` was built from the ORIGINAL hand-made schema, not from schema_reconstructed.sql.
-- Its row-level-security rules have other names and, in two places, are weaker (see docs/PHASE12_APPLY_PLAN.md, section 2).
-- The repository's migrations (phase 7, 8, 9, 12) assume the reconstructed baseline and fail on the live database: they call
-- public.can_access() / public.is_treating_clinician(), which the live database does not have. This file brings the live database
-- to that baseline. It deletes no table, no column and no row. Every policy it removes is named exactly; none is removed by pattern.
-- Safe to run more than once. Rollback: rollback_live_baseline_alignment.sql (re-creates the removed policies verbatim).
-- Run it BEFORE migration_phase2_*, phase7, phase8, phase10, and well before phase 9 and phase 12.
begin;

-- 1. The two helper functions every later rule uses (copied unchanged from schema_reconstructed.sql).
create or replace function public.can_access(pid uuid) returns boolean language sql stable security invoker as
$$ select exists (select 1 from public.patients p where p.id = pid and auth.uid() in (p.user_id, p.clinician_id)) $$;
create or replace function public.is_treating_clinician(pid uuid) returns boolean language sql stable security invoker as
$$ select exists (select 1 from public.patients p where p.id = pid and p.clinician_id = auth.uid()) $$;

-- 2. profiles. Live: any signed-in user may UPDATE their own profile row (including `role`) and may INSERT one with role 'clinician'.
--    The application never changes a profile with the user's own login, so both are removed; clinician profiles are made by the
--    server (service role) after the invite-code check. Reading your own profile is unchanged.
drop policy if exists "Users can insert own profile" on public.profiles;
drop policy if exists "Users can update own profile" on public.profiles;
drop policy if exists "Users can view own profile" on public.profiles;
drop policy if exists profiles_select_own on public.profiles;
create policy profiles_select_own on public.profiles for select using (id = auth.uid());
drop policy if exists profiles_insert_own on public.profiles;
create policy profiles_insert_own on public.profiles for insert with check (id = auth.uid() and role <> 'clinician');

-- 3. patients. Same people may read and change; a clinician-created record now needs a clinician profile.
drop policy if exists "Owner patient or assigned clinician can view" on public.patients;
drop policy if exists "Owner patient or assigned clinician can update" on public.patients;
drop policy if exists "Users can insert as their own patient or clinician role" on public.patients;
drop policy if exists patients_select on public.patients;
create policy patients_select on public.patients for select using (auth.uid() in (user_id, clinician_id));
drop policy if exists patients_insert on public.patients;
create policy patients_insert on public.patients for insert with check (
    user_id = auth.uid()
    or (clinician_id = auth.uid() and user_id is null
        and exists (select 1 from public.profiles where id = auth.uid() and role = 'clinician')));
drop policy if exists patients_update on public.patients;
create policy patients_update on public.patients for update
    using (auth.uid() in (user_id, clinician_id)) with check (auth.uid() in (user_id, clinician_id));

-- 4. The clinical tables: the same "patient or treating clinician" rule under the names the later migrations expect.
do $$
declare t text;
begin
    foreach t in array array['conditions','allergies','medications','longitudinal_metrics','metric_readings',
                             'observations','workflows','agent_event_log','audit_events','actions','alerts'] loop
        execute format('drop policy if exists %I on public.%I', 'patient or clinician can view own ' || t, t);
        execute format('drop policy if exists %I on public.%I', 'patient or clinician can insert own ' || t, t);
        execute format('drop policy if exists %I on public.%I', 'patient or clinician can update own ' || t, t);
        execute format('drop policy if exists %I on public.%I', t || '_select', t);
        execute format('create policy %I on public.%I for select using (public.can_access(patient_id))', t || '_select', t);
        execute format('drop policy if exists %I on public.%I', t || '_insert', t);
        execute format('create policy %I on public.%I for insert with check (public.can_access(patient_id))', t || '_insert', t);
    end loop;
end $$;

drop policy if exists workflows_update on public.workflows;
create policy workflows_update on public.workflows for update
    using (public.can_access(patient_id)) with check (public.can_access(patient_id));
drop policy if exists actions_update on public.actions;
create policy actions_update on public.actions for update
    using (public.is_treating_clinician(patient_id) or (public.can_access(patient_id) and not requires_human_approval))
    with check (public.is_treating_clinician(patient_id)
                or (public.can_access(patient_id) and not requires_human_approval and approved_by is null));
drop policy if exists alerts_update on public.alerts;
create policy alerts_update on public.alerts for update
    using (public.is_treating_clinician(patient_id)) with check (public.is_treating_clinician(patient_id));
drop policy if exists agent_event_log_delete on public.agent_event_log;
create policy agent_event_log_delete on public.agent_event_log for delete using (public.can_access(patient_id) and exists (
    select 1 from public.workflows w where w.id = workflow_id and w.result_json->>'persist_state' <> 'complete'));
drop policy if exists actions_delete on public.actions;
create policy actions_delete on public.actions for delete using (public.can_access(patient_id) and exists (
    select 1 from public.workflows w where w.id = workflow_id and w.result_json->>'persist_state' <> 'complete'));
drop policy if exists observations_delete_report on public.observations;
create policy observations_delete_report on public.observations for delete
    using (public.can_access(patient_id) and payload->>'kind' = 'lab_report');

-- 5. Two timestamp columns the later migrations and the app expect. Existing rows get the time of this migration.
alter table public.medications add column if not exists created_at timestamptz not null default now();
alter table public.observations add column if not exists created_at timestamptz not null default now();

-- 6. audit_events.workflow_id. Live: NOT NULL. The application records many events that belong to no assessment run (consent
--    changes, caregiver invitations and acceptances, record exports, erasure); on the live schema every one of those inserts is
--    refused, so the audit trail silently loses them. The baseline (schema_reconstructed.sql) allows NULL. Relaxing a NOT NULL
--    changes no row and cannot fail on existing data.
alter table public.audit_events alter column workflow_id drop not null;

commit;
