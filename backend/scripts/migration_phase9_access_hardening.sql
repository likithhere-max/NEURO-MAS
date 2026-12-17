-- Access hardening: closes things a signed-in user could do by calling the database API directly, past the app's own
-- checks. NOT EXECUTED on any live project. Apply to a TEST project first. Safe to run more than once. Deletes no data.
-- Needs schema + phase2 + phase7. Rollback: rollback_phase9_access_hardening.sql
begin;

-- 1. A new action can never arrive already approved, and one that needs approval can only arrive as pending.
drop policy if exists actions_insert on public.actions;
create policy actions_insert on public.actions for insert with check (
    public.can_access(patient_id) and approved_by is null
    and case when requires_human_approval then status = 'pending_approval' else status in ('proposed', 'executed') end);

-- 2. A new alert is always open and unacknowledged.
drop policy if exists alerts_insert on public.alerts;
create policy alerts_insert on public.alerts for insert with check (
    public.can_access(patient_id) and status = 'open' and acknowledged_by is null and acknowledged_at is null);

-- 3. Who may see a record (owner account and treating clinician) cannot be changed by an end user.
create or replace function public.guard_patient_access() returns trigger language plpgsql as $$
begin
    if current_user in ('authenticated', 'anon')
       and (new.user_id is distinct from old.user_id or new.clinician_id is distinct from old.clinician_id) then
        raise exception 'patient access assignment cannot be changed by this account' using errcode = '42501';
    end if;
    return new;
end $$;
drop trigger if exists patients_guard_access on public.patients;
create trigger patients_guard_access before update on public.patients
    for each row execute function public.guard_patient_access();

-- 4. Record who wrote each row. The database sets it; the caller cannot choose it. Older rows stay NULL.
alter table public.audit_events add column if not exists actor_id uuid;
alter table public.conditions add column if not exists created_by uuid;
alter table public.allergies add column if not exists created_by uuid;
alter table public.medications add column if not exists created_by uuid;
alter table public.metric_readings add column if not exists created_by uuid;

create or replace function public.stamp_actor_id() returns trigger language plpgsql as $$
begin
    new.actor_id := auth.uid();
    return new;
end $$;
drop trigger if exists audit_events_actor on public.audit_events;
create trigger audit_events_actor before insert on public.audit_events
    for each row execute function public.stamp_actor_id();

create or replace function public.stamp_created_by() returns trigger language plpgsql as $$
begin
    if current_user in ('authenticated', 'anon') then
        if tg_op = 'INSERT' then new.created_by := auth.uid(); else new.created_by := old.created_by; end if;
    end if;
    return new;
end $$;

-- 5. Only the treating clinician, or whoever added a row, may delete it (was: anyone with access to the record).
do $$
declare t text;
begin
    foreach t in array array['conditions', 'allergies', 'medications', 'metric_readings'] loop
        execute format('drop trigger if exists %I on public.%I', t || '_created_by', t);
        execute format('create trigger %I before insert or update on public.%I for each row execute function public.stamp_created_by()',
                       t || '_created_by', t);
        execute format('drop policy if exists %I on public.%I', t || '_delete', t);
        execute format('create policy %I on public.%I for delete using (public.is_treating_clinician(patient_id) or '
                       '(public.can_access(patient_id) and created_by = auth.uid()))', t || '_delete', t);
    end loop;
end $$;

-- 6. The app tags assessment inputs with their run. Projects built from an earlier copy of the reconstructed schema lack
--    this column, and every assessment with symptoms then fails to finish. A no-op where the column exists.
alter table public.observations add column if not exists workflow_id uuid references public.workflows(id) on delete set null;

commit;
