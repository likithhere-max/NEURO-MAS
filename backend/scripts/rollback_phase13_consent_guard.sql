begin;
drop trigger if exists patients_guard_ai_consent on public.patients;
drop function if exists public.guard_ai_consent();
commit;
