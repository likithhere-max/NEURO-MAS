-- Undoes migration_phase9_access_hardening.sql. Restores the earlier (more permissive) rules.
-- The actor_id / created_by columns are KEPT: dropping them would destroy provenance, and the earlier rules ignore them.
begin;
drop trigger if exists patients_guard_access on public.patients;
drop function if exists public.guard_patient_access();
drop trigger if exists audit_events_actor on public.audit_events;
drop function if exists public.stamp_actor_id();
do $$
declare t text;
begin
    foreach t in array array['conditions', 'allergies', 'medications', 'metric_readings'] loop
        execute format('drop trigger if exists %I on public.%I', t || '_created_by', t);
        execute format('drop policy if exists %I on public.%I', t || '_delete', t);
        execute format('create policy %I on public.%I for delete using (public.can_access(patient_id))', t || '_delete', t);
    end loop;
end $$;
drop function if exists public.stamp_created_by();
drop policy if exists actions_insert on public.actions;
create policy actions_insert on public.actions for insert with check (public.can_access(patient_id));
drop policy if exists alerts_insert on public.alerts;
create policy alerts_insert on public.alerts for insert with check (public.can_access(patient_id));
commit;
