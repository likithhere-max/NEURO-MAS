-- OPTIONAL, PREPARED ONLY. NOT EXECUTED on any live project. Safe to run more than once. Deletes and changes no row.
-- The API already lets only the patient consent (app/core/consent.py). This closes the same door for a signed-in user who
-- calls the database API directly: without it a treating clinician could write a consent row naming the patient.
-- Needs phase2 (privacy). Rollback: rollback_phase13_consent_guard.sql
begin;
create or replace function public.guard_ai_consent() returns trigger language plpgsql as $$
begin
    if current_user not in ('authenticated', 'anon') then
        return new;
    end if;
    if tg_op = 'INSERT' then                       -- a new record never starts with consent
        new.external_ai_consent := false;
        new.external_ai_consent_at := null;
        new.external_ai_consent_by := null;
        return new;
    end if;
    if new.external_ai_consent is distinct from old.external_ai_consent
       or new.external_ai_consent_at is distinct from old.external_ai_consent_at
       or new.external_ai_consent_by is distinct from old.external_ai_consent_by then
        if new.external_ai_consent and old.user_id is not null and old.user_id is distinct from auth.uid() then
            raise exception 'only the patient can give this consent' using errcode = '42501';
        end if;
        new.external_ai_consent_by := auth.uid();  -- the database says who and when; the caller cannot choose
        new.external_ai_consent_at := now();
    end if;
    return new;
end $$;
drop trigger if exists patients_guard_ai_consent on public.patients;
create trigger patients_guard_ai_consent before insert or update on public.patients
    for each row execute function public.guard_ai_consent();
commit;
