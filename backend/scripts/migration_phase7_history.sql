-- Medication start/stop dates, plus the update/delete rights the app needs. Safe to run more than once.
alter table public.medications add column if not exists started_on date;
alter table public.medications add column if not exists stopped_on date;
alter table public.medications drop constraint if exists medications_dates_ordered;
alter table public.medications add constraint medications_dates_ordered
    check (stopped_on is null or started_on is null or stopped_on >= started_on);

drop policy if exists medications_update on public.medications;
create policy medications_update on public.medications for update
    using (public.can_access(patient_id)) with check (public.can_access(patient_id));

-- A report save that fails half way removes the rows it had just written.
do $$
declare t text;
begin
    foreach t in array array['medications','allergies','conditions','metric_readings'] loop
        execute format('drop policy if exists %I on public.%I', t || '_delete', t);
        execute format('create policy %I on public.%I for delete using (public.can_access(patient_id))', t || '_delete', t);
    end loop;
end $$;
