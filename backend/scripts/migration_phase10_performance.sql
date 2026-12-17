-- Performance only: indexes, and the same read rule written so it is evaluated once per query instead of once per row.
-- Who can see which row does not change. NOT EXECUTED on any live project. Apply to a TEST project first. Safe to run
-- more than once. Rollback: rollback_phase10_performance.sql. Measured with scripts/profile_local_db.py and EXPLAIN.
-- On a large live table, `create index` blocks writes while it runs.
begin;

create index if not exists patients_clinician_idx on public.patients (clinician_id);
create index if not exists patients_user_idx on public.patients (user_id);
create index if not exists conditions_patient_idx on public.conditions (patient_id);
create index if not exists allergies_patient_idx on public.allergies (patient_id);
create index if not exists medications_patient_idx on public.medications (patient_id);
create index if not exists longitudinal_metrics_patient_idx on public.longitudinal_metrics (patient_id);
create index if not exists agent_event_log_patient_idx on public.agent_event_log (patient_id, "timestamp" desc);
create index if not exists actions_patient_idx on public.actions (patient_id);
create index if not exists actions_workflow_idx on public.actions (workflow_id);
create index if not exists actions_pending_idx on public.actions (patient_id) where status = 'pending_approval';
create index if not exists audit_events_workflow_idx on public.audit_events (workflow_id);
create index if not exists alerts_workflow_idx on public.alerts (workflow_id);

do $$
declare t text;
begin
    foreach t in array array['conditions','allergies','medications','longitudinal_metrics','metric_readings',
                             'observations','workflows','agent_event_log','audit_events','actions','alerts'] loop
        execute format('drop policy if exists %I on public.%I', t || '_select', t);
        execute format('create policy %I on public.%I for select using (patient_id in '
                       '(select p.id from public.patients p where (select auth.uid()) in (p.user_id, p.clinician_id)))',
                       t || '_select', t);
    end loop;
end $$;

commit;
