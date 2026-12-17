-- Undoes migration_phase10_performance.sql.
begin;
do $$
declare t text;
begin
    foreach t in array array['conditions','allergies','medications','longitudinal_metrics','metric_readings',
                             'observations','workflows','agent_event_log','audit_events','actions','alerts'] loop
        execute format('drop policy if exists %I on public.%I', t || '_select', t);
        execute format('create policy %I on public.%I for select using (public.can_access(patient_id))', t || '_select', t);
    end loop;
end $$;
drop index if exists public.patients_clinician_idx, public.patients_user_idx, public.conditions_patient_idx,
    public.allergies_patient_idx, public.medications_patient_idx, public.longitudinal_metrics_patient_idx,
    public.agent_event_log_patient_idx, public.actions_patient_idx, public.actions_workflow_idx,
    public.actions_pending_idx, public.audit_events_workflow_idx, public.alerts_workflow_idx;
commit;
