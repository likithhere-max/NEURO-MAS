-- Caregivers: invitation and consent, permission levels, revocation, notification preferences, emergency contacts.
-- Safe to run more than once. Adds two tables and four functions; it changes no existing table or policy.
-- A caregiver gets NO direct access to any clinical table. The only way in is caregiver_shared_data(), which returns
-- a short list of fields according to the permission the patient chose, and writes an audit record each time.

create table if not exists public.caregiver_links (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    invite_email text not null,
    relationship text not null default '',
    permission text not null default 'alerts' check (permission in ('alerts', 'monitoring', 'records')),
    status text not null default 'invited' check (status in ('invited', 'active', 'revoked')),
    token_hash text not null unique,
    expires_at timestamptz not null default now() + interval '7 days',
    caregiver_user_id uuid references auth.users(id) on delete cascade,
    caregiver_name text,
    notify text not null default 'emergency_only' check (notify in ('off', 'emergency_only', 'all')),
    is_emergency_contact boolean not null default false,
    consented_at timestamptz not null default now(),
    accepted_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz not null default now(),
    check (status <> 'active' or caregiver_user_id is not null)
);
create unique index if not exists caregiver_links_one_live on public.caregiver_links (patient_id, lower(invite_email))
    where status <> 'revoked';
create index if not exists caregiver_links_caregiver on public.caregiver_links (caregiver_user_id);
-- How much of an alert this caregiver sees. Chosen by the patient. 'full' also needs permission = 'records'.
alter table public.caregiver_links add column if not exists alert_detail text not null default 'minimal'
    check (alert_detail in ('minimal', 'summary', 'full'));

create table if not exists public.emergency_contacts (
    id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references public.patients(id) on delete cascade,
    name text not null,
    phone text not null,
    relationship text not null default '',
    priority int not null default 1 check (priority between 1 and 9),
    created_at timestamptz not null default now()
);
create index if not exists emergency_contacts_patient on public.emergency_contacts (patient_id, priority);

create or replace function public.owns_patient(pid uuid) returns boolean language sql stable security invoker as
$$ select exists (select 1 from public.patients p where p.id = pid and p.user_id = auth.uid()) $$;

alter table public.caregiver_links enable row level security;
drop policy if exists caregiver_links_select on public.caregiver_links;
create policy caregiver_links_select on public.caregiver_links for select
    using (public.can_access(patient_id) or caregiver_user_id = auth.uid());
-- Only the patient can invite: the consent is theirs, not the clinician's.
drop policy if exists caregiver_links_insert on public.caregiver_links;
create policy caregiver_links_insert on public.caregiver_links for insert with check (
    public.owns_patient(patient_id) and status = 'invited' and caregiver_user_id is null and accepted_at is null);
drop policy if exists caregiver_links_update on public.caregiver_links;
create policy caregiver_links_update on public.caregiver_links for update
    using (public.owns_patient(patient_id) and status <> 'revoked')
    with check (public.owns_patient(patient_id));
-- The patient may change these columns only; who the caregiver is can be set only by accepting the invitation.
revoke update on public.caregiver_links from authenticated, anon;
grant update (permission, alert_detail, status, relationship, is_emergency_contact, revoked_at) on public.caregiver_links to authenticated;
revoke delete on public.caregiver_links from authenticated, anon;      -- kept for the audit trail

alter table public.emergency_contacts enable row level security;
drop policy if exists emergency_contacts_all on public.emergency_contacts;
create policy emergency_contacts_all on public.emergency_contacts for all
    using (public.can_access(patient_id)) with check (public.can_access(patient_id));

create or replace function public.audit_caregiver_link() returns trigger language plpgsql security definer
set search_path = public as $$
begin
    insert into audit_events (patient_id, event, detail_json)
    values (new.patient_id,
            case when tg_op = 'INSERT' then 'caregiver_invited'
                 when new.status = 'revoked' and old.status <> 'revoked' then 'caregiver_revoked'
                 when new.status = 'active' and old.status = 'invited' then 'caregiver_accepted'
                 else 'caregiver_changed' end,
            jsonb_build_object('link_id', new.id, 'by', auth.uid(), 'permission', new.permission,
                               'alert_detail', new.alert_detail, 'status', new.status, 'notify', new.notify));
    return new;
end $$;
drop trigger if exists caregiver_links_audit on public.caregiver_links;
create trigger caregiver_links_audit after insert or update on public.caregiver_links
    for each row execute function public.audit_caregiver_link();

-- Who changed the emergency contacts, and when. Ids only: no names or phone numbers in the audit trail.
create or replace function public.audit_emergency_contact() returns trigger language plpgsql security definer
set search_path = public as $$
declare c public.emergency_contacts%rowtype;
begin
    if tg_op = 'DELETE' then c := old; else c := new; end if;
    if exists (select 1 from patients where id = c.patient_id) then   -- not while the patient itself is being deleted
        insert into audit_events (patient_id, event, detail_json)
        values (c.patient_id, 'emergency_contact_' || lower(tg_op), jsonb_build_object('contact_id', c.id, 'by', auth.uid()));
    end if;
    return null;
end $$;
drop trigger if exists emergency_contacts_audit on public.emergency_contacts;
create trigger emergency_contacts_audit after insert or update or delete on public.emergency_contacts
    for each row execute function public.audit_emergency_contact();

-- Accepting needs BOTH the one-time code and a signed-in account with the invited email address.
create or replace function public.caregiver_accept(code text) returns uuid language plpgsql security definer
set search_path = public as $$
declare found uuid;
begin
    if auth.uid() is null then return null; end if;
    update caregiver_links l set status = 'active', caregiver_user_id = auth.uid(), accepted_at = now(),
           caregiver_name = coalesce((select full_name from profiles where id = auth.uid()), l.invite_email)
     where l.token_hash = encode(sha256(convert_to(code, 'UTF8')), 'hex')
       and l.status = 'invited' and l.expires_at > now()
       and lower(l.invite_email) = lower(auth.jwt() ->> 'email')
       and not exists (select 1 from patients p where p.id = l.patient_id and p.user_id = auth.uid())
    returning l.id into found;
    return found;
end $$;

-- A caregiver can change their own notification choice, or leave. Nothing else.
create or replace function public.caregiver_set_notify(link uuid, choice text) returns boolean language plpgsql
security definer set search_path = public as $$
begin
    update caregiver_links set notify = choice
     where id = link and caregiver_user_id = auth.uid() and status = 'active' and choice in ('off', 'emergency_only', 'all');
    return found;
end $$;
create or replace function public.caregiver_leave(link uuid) returns boolean language plpgsql security definer
set search_path = public as $$
begin
    update caregiver_links set status = 'revoked', revoked_at = now()
     where id = link and caregiver_user_id = auth.uid() and status = 'active';
    return found;
end $$;

create or replace function public.caregiver_shared_data(pid uuid) returns jsonb language plpgsql security definer
set search_path = public as $$
declare link caregiver_links%rowtype; out jsonb; detail text;
begin
    select * into link from caregiver_links
     where patient_id = pid and caregiver_user_id = auth.uid() and status = 'active';
    if not found then return null; end if;
    -- Minimum necessary: free-text alert reasons can name conditions, medicines and symptoms.
    detail := case when link.alert_detail = 'full' and link.permission <> 'records' then 'summary'
                   else link.alert_detail end;
    out := jsonb_build_object(
        'permission', link.permission,
        'alert_detail', detail,
        'patient_name', (select full_name from patients where id = pid),
        'alerts', coalesce((select jsonb_agg(
                       jsonb_build_object('status', a.status, 'created_at', a.created_at)
                       || case when detail in ('summary', 'full') then jsonb_build_object('severity', a.severity)
                               else '{}'::jsonb end
                       || case when detail = 'full' then jsonb_build_object('reason', a.reason) else '{}'::jsonb end
                       order by a.created_at desc)
                   from (select severity, reason, status, created_at from alerts
                         where patient_id = pid order by created_at desc limit 20) a), '[]'::jsonb));
    if link.permission in ('monitoring', 'records') then
        out := out || jsonb_build_object(
            'medications', coalesce((select jsonb_agg(m) from (select name, schedule, adherence_pct_30d from medications
                            where patient_id = pid and active order by name) m), '[]'::jsonb),
            'readings', coalesce((select jsonb_agg(r) from (select metric, value, recorded_at from metric_readings
                         where patient_id = pid and recorded_at > now() - interval '90 days'
                         order by recorded_at desc limit 200) r), '[]'::jsonb));
    end if;
    if link.permission = 'records' then
        out := out || jsonb_build_object(
            'conditions', coalesce((select jsonb_agg(c) from (select preferred_name, stage from conditions
                           where patient_id = pid) c), '[]'::jsonb),
            'allergies', coalesce((select jsonb_agg(s.substance) from allergies s where s.patient_id = pid), '[]'::jsonb));
    end if;
    insert into audit_events (patient_id, event, detail_json)
    values (pid, 'caregiver_viewed', jsonb_build_object('link_id', link.id, 'by', auth.uid(), 'permission', link.permission));
    return out;
end $$;

revoke execute on function public.caregiver_accept(text), public.caregiver_set_notify(uuid, text),
    public.caregiver_leave(uuid), public.caregiver_shared_data(uuid) from public, anon;
grant execute on function public.caregiver_accept(text), public.caregiver_set_notify(uuid, text),
    public.caregiver_leave(uuid), public.caregiver_shared_data(uuid) to authenticated;
