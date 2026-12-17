-- NEURO-MAS base schema + row-level security, RECONSTRUCTED FROM THE APPLICATION CODE.
-- It is NOT a dump of the live Supabase project. Use it for a NEW or TEST project only; do not run it over the live one.
-- Order: this file, then migration_symptom_assessments_chat_messages.sql, migration_phase2_privacy.sql,
--        migration_phase2_persistence.sql, migration_phase2_notifications.sql.
-- Verified against local PostgreSQL by scripts/verify_rls.sh (with a stand-in for Supabase's auth schema).

create table public.profiles (
    id uuid primary key references auth.users(id) on delete cascade,
    full_name text not null,
    role text not null check (role in ('clinician', 'patient', 'caregiver')),
    created_at timestamptz not null default now()
);
create table public.patients (
    id uuid primary key default gen_random_uuid(),
    full_name text not null,
    age int,
    sex text,
    preferred_language text,
    notification_opt_in boolean not null default true,
    user_id uuid references auth.users(id) on delete set null,
    clinician_id uuid references public.profiles(id) on delete set null,
    created_at timestamptz not null default now()
);
create table public.conditions (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    disease_id text not null, preferred_name text not null, subtype text, stage text, diagnosed_at timestamptz
);
create table public.allergies (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    substance text not null
);
create table public.medications (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    name text not null, active boolean not null default true, schedule text, adherence_pct_30d double precision,
    created_at timestamptz not null default now()
);
create table public.longitudinal_metrics (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    metric text not null, baseline_value double precision, current_value double precision,
    "window" text not null default 'unspecified'
);
create table public.metric_readings (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    metric text not null, value double precision not null, recorded_at timestamptz not null default now()
);
create table public.observations (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    modality text not null, payload jsonb not null default '{}'::jsonb, created_at timestamptz not null default now()
);
create table public.workflows (
    id uuid primary key,
    patient_id uuid not null references public.patients(id) on delete cascade,
    trigger_reason text, status text not null, is_emergency boolean not null default false,
    started_at timestamptz, completed_at timestamptz, result_json jsonb not null default '{}'::jsonb
);
create table public.agent_event_log (
    id uuid primary key default gen_random_uuid(),
    workflow_id uuid not null references public.workflows(id) on delete cascade,
    patient_id uuid not null references public.patients(id) on delete cascade,
    agent_name text not null, status text not null, confidence double precision, result_json jsonb,
    "timestamp" timestamptz not null default now()
);
create table public.audit_events (
    id uuid primary key default gen_random_uuid(),
    workflow_id uuid references public.workflows(id) on delete cascade,
    patient_id uuid not null references public.patients(id) on delete cascade,
    event text not null, detail_json jsonb, "timestamp" timestamptz not null default now()
);
create table public.actions (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    workflow_id uuid references public.workflows(id) on delete cascade,
    action_type text not null, reason text, evidence_json jsonb, risk_level text, autonomy_level int,
    requires_human_approval boolean not null default true, approved_by uuid, status text not null,
    safety_reasons_json jsonb
);
create table public.alerts (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    workflow_id uuid references public.workflows(id) on delete cascade,   -- null allowed: delivery-failure alerts
    severity text not null, reason text not null, evidence_json jsonb, status text not null default 'open',
    acknowledged_by uuid, acknowledged_at timestamptz, created_at timestamptz not null default now()
);
-- Assessment inputs are tagged with the run that used them (the app writes this column).
alter table public.observations add column workflow_id uuid references public.workflows(id) on delete set null;
create index on public.metric_readings (patient_id, recorded_at);
create index on public.observations (patient_id, modality);
create index on public.workflows (patient_id, started_at desc);
create index on public.agent_event_log (workflow_id);
create index on public.audit_events (patient_id, "timestamp");
create index on public.alerts (patient_id, created_at desc);

-- Row-level security -----------------------------------------------------------------------------------------------
create function public.can_access(pid uuid) returns boolean language sql stable security invoker as
$$ select exists (select 1 from public.patients p where p.id = pid and auth.uid() in (p.user_id, p.clinician_id)) $$;
create function public.is_treating_clinician(pid uuid) returns boolean language sql stable security invoker as
$$ select exists (select 1 from public.patients p where p.id = pid and p.clinician_id = auth.uid()) $$;

alter table public.profiles enable row level security;
create policy profiles_select_own on public.profiles for select using (id = auth.uid());
-- Clinician profiles are created by the server (service role) after the invite code check. No update policy:
-- nobody can promote themselves.
create policy profiles_insert_own on public.profiles for insert with check (id = auth.uid() and role <> 'clinician');

alter table public.patients enable row level security;
create policy patients_select on public.patients for select using (auth.uid() in (user_id, clinician_id));
create policy patients_insert on public.patients for insert with check (
    user_id = auth.uid()
    or (clinician_id = auth.uid() and user_id is null
        and exists (select 1 from public.profiles where id = auth.uid() and role = 'clinician')));
create policy patients_update on public.patients for update
    using (auth.uid() in (user_id, clinician_id)) with check (auth.uid() in (user_id, clinician_id));

do $$
declare t text;
begin
    foreach t in array array['conditions','allergies','medications','longitudinal_metrics','metric_readings',
                             'observations','workflows','agent_event_log','audit_events','actions','alerts'] loop
        execute format('alter table public.%I enable row level security', t);
        execute format('create policy %I on public.%I for select using (public.can_access(patient_id))', t || '_select', t);
        execute format('create policy %I on public.%I for insert with check (public.can_access(patient_id))', t || '_insert', t);
    end loop;
end $$;

create policy workflows_update on public.workflows for update
    using (public.can_access(patient_id)) with check (public.can_access(patient_id));
-- Rows of an unfinished run may be rewritten on retry; a completed run cannot be altered. audit_events is append-only.
create policy agent_event_log_delete on public.agent_event_log for delete using (public.can_access(patient_id) and exists (
    select 1 from public.workflows w where w.id = workflow_id and w.result_json->>'persist_state' <> 'complete'));
create policy actions_delete on public.actions for delete using (public.can_access(patient_id) and exists (
    select 1 from public.workflows w where w.id = workflow_id and w.result_json->>'persist_state' <> 'complete'));
-- Actions needing approval can only be changed by the treating clinician.
create policy actions_update on public.actions for update
    using (public.is_treating_clinician(patient_id) or (public.can_access(patient_id) and not requires_human_approval))
    with check (public.is_treating_clinician(patient_id)
                or (public.can_access(patient_id) and not requires_human_approval and approved_by is null));
create policy alerts_update on public.alerts for update
    using (public.is_treating_clinician(patient_id)) with check (public.is_treating_clinician(patient_id));
-- Only the report-provenance row may be removed (used when a report save fails half way).
create policy observations_delete_report on public.observations for delete
    using (public.can_access(patient_id) and payload->>'kind' = 'lab_report');
