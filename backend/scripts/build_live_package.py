"""
Builds the SQL execution package for the EXISTING live project `neuro-mas` from the repository's migration files:

    backend/scripts/live_package/
        00_preflight_readonly.sql      read-only; run first and keep the output
        10_stage1_alignment_additive.sql   alignment + phase2 (3) + phase7 + phase8 + phase10, ONE transaction
        20_stage2_lockdown.sql         phase9 + phase12, ONE transaction (only after the new backend is live)
        30_postcheck_readonly.sql      read-only; run after each stage
        80_rollback_stage2.sql         back to the state after stage 1 (re-opens patient writes)
        90_rollback_stage1.sql         back to the live rules read on 2026-12-20 (keeps added columns/tables and their data)

Each stage: refuses to start if the live project has a row-level-security policy this package does not know (drift since the
read-only inspection), runs with lock and statement time limits, counts every pre-existing table before and after and aborts
if any count changed, and checks its own result before COMMIT. A failure anywhere rolls the whole stage back.

    python scripts/build_live_package.py          # (re)write the files
    python scripts/build_live_package.py --check  # exit 1 if the committed files differ from what the sources produce

The stage files contain plain SQL only (no psql backslash commands), so they work in the Supabase SQL editor and in psql.
NOTHING here connects to a database.
"""
import hashlib
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "live_package"

STAGE1 = ["migration_live_baseline_alignment", "migration_phase2_privacy", "migration_phase2_persistence",
          "migration_phase2_notifications", "migration_phase7_history", "migration_phase8_caregivers",
          "migration_phase10_performance"]
STAGE2 = ["migration_phase9_access_hardening", "migration_phase12_server_controlled_results"]

# The 16 tables that existed on the live project when it was read (2026-12-20). Their row counts must not change.
LIVE_TABLES = ["actions", "agent_event_log", "alerts", "allergies", "audit_events", "chat_messages", "conditions",
               "knowledge_chunks", "longitudinal_metrics", "medications", "metric_readings", "observations", "patients",
               "profiles", "symptom_assessments", "workflows"]
PROTECTED = ["workflows", "agent_event_log", "audit_events", "symptom_assessments", "chat_messages", "actions", "alerts"]
CLINICAL = ["conditions", "allergies", "medications", "longitudinal_metrics", "metric_readings", "observations",
            "workflows", "agent_event_log", "audit_events", "actions", "alerts"]

# Every policy name this package may meet: the live ones read on 2026-12-20, and those this package or its rollbacks create.
LEGACY = (["actions:patient or clinician can insert own actions", "actions:patient or clinician can update own actions",
           "alerts:patient or clinician can insert own alerts", "alerts:patient or clinician can update own alerts",
           "chat_messages:chat_messages_insert_own", "chat_messages:chat_messages_select_own",
           "knowledge_chunks:Anyone authenticated can read knowledge chunks",
           "patients:Owner patient or assigned clinician can update", "patients:Owner patient or assigned clinician can view",
           "patients:Users can insert as their own patient or clinician role", "profiles:Users can insert own profile",
           "profiles:Users can update own profile", "profiles:Users can view own profile",
           "symptom_assessments:symptom_assessments_insert_own", "symptom_assessments:symptom_assessments_select_own"]
          + [f"{t}:patient or clinician can view own {t}" for t in CLINICAL]
          + [f"{t}:patient or clinician can insert own {t}" for t in CLINICAL if t not in ("actions", "alerts")])
KNOWN = sorted(set(LEGACY
                   + [f"{t}:{t}_select" for t in CLINICAL] + [f"{t}:{t}_insert" for t in CLINICAL]
                   + [f"{t}:{t}_delete" for t in ("conditions", "allergies", "medications", "metric_readings")]
                   + ["actions:actions_update", "alerts:alerts_update", "observations:observations_delete_report",
                      "medications:medications_update", "profiles:profiles_select_own", "profiles:profiles_insert_own",
                      "patients:patients_select", "patients:patients_insert", "patients:patients_update",
                      "caregiver_links:caregiver_links_select", "caregiver_links:caregiver_links_insert",
                      "caregiver_links:caregiver_links_update", "emergency_contacts:emergency_contacts_all",
                      "actions:actions_update_clinician", "alerts:alerts_update_clinician"]))


def body(name: str) -> str:
    """The migration's SQL without its own top-level begin;/commit; (the stage supplies one transaction)."""
    text = (HERE / f"{name}.sql").read_text()
    lines = text.splitlines()
    tx = [i for i, l in enumerate(lines) if l.strip().lower() in ("begin;", "commit;")]
    if len(tx) not in (0, 2):
        raise SystemExit(f"{name}: expected 0 or 2 top-level begin/commit lines, found {len(tx)}")
    kept = [l for i, l in enumerate(lines) if i not in tx]
    return "\n".join(kept).strip() + "\n"


def sha(name: str) -> str:
    return hashlib.sha256((HERE / f"{name}.sql").read_bytes()).hexdigest()[:16]


def q(items):
    return ", ".join("'" + i.replace("'", "''") + "'" for i in items)


def guard_and_counts(stage: str) -> str:
    counts = " union all\n    ".join(f"select '{t}'::text, count(*) from public.{t}" for t in LIVE_TABLES)
    return f"""set local lock_timeout = '5s';        -- wait at most 5 s for a table lock, then fail (and roll back) instead of queueing
set local statement_timeout = '120s';
set local idle_in_transaction_session_timeout = '300s';

-- Refuse to run on a project whose rules changed since the read-only inspection (a policy this package does not know).
do $guard$
declare unknown text;
begin
    select string_agg(tablename || ':' || policyname, ', ') into unknown
    from pg_policies
    where schemaname = 'public'
      and (tablename || ':' || policyname) not in ({q(KNOWN)});
    if unknown is not null then
        raise exception '{stage}: STOPPED, unknown row-level-security policies on the live project: %. Nothing was changed. Run 00_preflight_readonly.sql and review.', unknown;
    end if;
end $guard$;

-- Row counts before (compared at the end; any difference aborts the stage).
create temp table _neurocare_counts_before (t, n) on commit drop as
    {counts};
"""


def counts_check(stage: str) -> str:
    return f"""
do $counts$
declare r record; now_n bigint; d text := '';
begin
    for r in select * from _neurocare_counts_before loop
        execute format('select count(*) from public.%I', r.t) into now_n;
        if now_n <> r.n then d := d || r.t || ' ' || r.n || '->' || now_n || ' '; end if;
    end loop;
    if d <> '' then
        raise exception '{stage}: STOPPED, row counts changed: %. Rolled back.', d;
    end if;
end $counts$;
"""


def header(title: str, sources: list[str], extra: str) -> str:
    src = "\n".join(f"--   {s}.sql  sha256:{sha(s)}" for s in sources)
    return f"""-- {title}
-- GENERATED by backend/scripts/build_live_package.py. Do not edit by hand; edit the source files and rebuild.
-- Target: the existing Supabase project `neuro-mas`. NOT EXECUTED by the assistant. Needs explicit approval and a verified backup.
-- Sources:
{src}
{extra}
-- How to run: Supabase dashboard > SQL Editor > New query > paste the WHOLE file > Run.  Or:
--   psql "$DB_URL" -v ON_ERROR_STOP=1 -f <this file>
-- It is one transaction: on any error nothing of this file is kept.
"""


def stage1() -> str:
    parts = [header("STAGE 1 of 2: alignment + additive migrations", STAGE1,
                    "-- Safe while the CURRENT (old) backend is still live: tested in a rehearsal, see docs/LIVE_MIGRATION_EXECUTION_PLAN.md.\n"
                    "-- Never widens what a signed-in user may write to the assessment tables."),
             "begin;\n", guard_and_counts("STAGE 1")]
    for name in STAGE1:
        parts.append(f"\n-- >>>>> {name}.sql\n{body(name)}-- <<<<< {name}.sql\n")
    parts.append(counts_check("STAGE 1"))
    parts.append(f"""
do $check$
declare missing text; bad text;
begin
    select string_agg(x, ', ') into missing from unnest(array[
        'function can_access', 'function is_treating_clinician', 'function owns_patient', 'function persist_workflow_atomic',
        'table notifications', 'table caregiver_links', 'table emergency_contacts']) x
    where not exists (select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
                      where n.nspname = 'public' and x = 'function ' || p.proname)
      and not exists (select 1 from pg_tables where schemaname = 'public' and x = 'table ' || tablename);
    if missing is not null then raise exception 'STAGE 1: STOPPED, missing after migration: %', missing; end if;

    select string_agg(table_name || '.' || column_name, ', ') into missing from (values
        ('patients', 'external_ai_consent'), ('workflows', 'idempotency_key'), ('medications', 'started_on'),
        ('medications', 'created_at'), ('observations', 'created_at')) v(table_name, column_name)
    where not exists (select 1 from information_schema.columns c where c.table_schema = 'public'
                      and c.table_name = v.table_name and c.column_name = v.column_name);
    if missing is not null then raise exception 'STAGE 1: STOPPED, missing columns: %', missing; end if;

    select string_agg(tablename || ':' || policyname, ', ') into bad from pg_policies
    where schemaname = 'public' and (tablename || ':' || policyname) in ({q(LEGACY[:0] + [l for l in LEGACY if not l.startswith(('knowledge_chunks', 'chat_messages', 'symptom_assessments'))])});
    if bad is not null then raise exception 'STAGE 1: STOPPED, legacy policies still present: %', bad; end if;

    select string_agg(tablename || ':' || policyname || ' ' || cmd, ', ') into bad from pg_policies
    where schemaname = 'public' and (
          (tablename = 'profiles' and cmd in ('UPDATE', 'DELETE', 'ALL'))
       or (tablename in ({q(PROTECTED)}) and cmd in ('DELETE', 'ALL'))
       or (tablename in ('workflows', 'agent_event_log', 'audit_events', 'symptom_assessments', 'chat_messages') and cmd = 'UPDATE'));
    if bad is not null then raise exception 'STAGE 1: STOPPED, a rule would widen write access: %', bad; end if;
end $check$;

commit;

-- Ask the database API to reload its schema cache (Supabase also does this automatically after DDL).
notify pgrst, 'reload schema';
""")
    return "".join(parts)


def stage2() -> str:
    parts = [header("STAGE 2 of 2: access hardening + server-controlled results", STAGE2,
                    "-- RUN ONLY AFTER the new backend (branch deploy/prep-2026-12-20, SERVER_CONTROLLED_RESULTS=true) is live and verified.\n"
                    "-- An older backend writes results with the user's login and is refused once this commits."),
             "begin;\n", guard_and_counts("STAGE 2")]
    parts.append("""
-- Stage 1 must be in place.
do $pre$
begin
    if not exists (select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
                   where n.nspname = 'public' and p.proname = 'is_treating_clinician')
       or not exists (select 1 from pg_tables where schemaname = 'public' and tablename = 'caregiver_links') then
        raise exception 'STAGE 2: STOPPED, stage 1 has not been applied. Nothing was changed.';
    end if;
end $pre$;
""")
    for name in STAGE2:
        parts.append(f"\n-- >>>>> {name}.sql\n{body(name)}-- <<<<< {name}.sql\n")
    parts.append(counts_check("STAGE 2"))
    parts.append(f"""
do $check$
declare bad text;
begin
    select string_agg(tablename || ':' || policyname, ', ') into bad from pg_policies
    where schemaname = 'public' and tablename in ({q(PROTECTED)}) and cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL')
      and policyname not in ('actions_update_clinician', 'alerts_update_clinician');
    if bad is not null then raise exception 'STAGE 2: STOPPED, write policies left on protected tables: %', bad; end if;

    select string_agg(t || ' ' || r || ' ' || p, ', ') into bad
    from unnest(array[{q(PROTECTED)}]) t, unnest(array['anon', 'authenticated']) r, unnest(array['INSERT', 'DELETE', 'TRUNCATE']) p
    where has_table_privilege(r, 'public.' || t, p);
    if bad is not null then raise exception 'STAGE 2: STOPPED, direct write rights remain: %', bad; end if;

    if has_function_privilege('authenticated', 'public.persist_workflow_atomic(jsonb)', 'execute') then
        raise exception 'STAGE 2: STOPPED, signed-in users can still call persist_workflow_atomic';
    end if;
    if not exists (select 1 from pg_trigger where tgname = 'patients_guard_access' and not tgisinternal) then
        raise exception 'STAGE 2: STOPPED, patients_guard_access trigger missing';
    end if;
end $check$;

commit;

notify pgrst, 'reload schema';
""")
    return "".join(parts)


ROLLBACK2_BODY = """
-- 1. Phase 12 reversed to the STAGE-1 state (not to the repository baseline: no update/delete rules on assessment tables
--    that the live project never had). Writes by signed-in users are re-opened exactly as after stage 1.
drop policy if exists actions_update_clinician on public.actions;
drop policy if exists alerts_update_clinician on public.alerts;
grant insert, update, delete on public.workflows, public.agent_event_log, public.audit_events, public.symptom_assessments,
      public.chat_messages, public.actions, public.alerts to authenticated;
drop policy if exists workflows_insert on public.workflows;
create policy workflows_insert on public.workflows for insert with check (public.can_access(patient_id));
drop policy if exists agent_event_log_insert on public.agent_event_log;
create policy agent_event_log_insert on public.agent_event_log for insert with check (public.can_access(patient_id));
drop policy if exists audit_events_insert on public.audit_events;
create policy audit_events_insert on public.audit_events for insert with check (public.can_access(patient_id));
drop policy if exists actions_update on public.actions;
create policy actions_update on public.actions for update
    using (public.is_treating_clinician(patient_id) or (public.can_access(patient_id) and not requires_human_approval))
    with check (public.is_treating_clinician(patient_id)
                or (public.can_access(patient_id) and not requires_human_approval and approved_by is null));
drop policy if exists alerts_update on public.alerts;
create policy alerts_update on public.alerts for update
    using (public.is_treating_clinician(patient_id)) with check (public.is_treating_clinician(patient_id));
-- The two original live rules, verbatim (read 2026-12-20).
drop policy if exists symptom_assessments_insert_own on public.symptom_assessments;
create policy symptom_assessments_insert_own on public.symptom_assessments for insert to public
    with check (exists (select 1 from public.patients p where p.id = symptom_assessments.patient_id
                        and (auth.uid() = p.user_id or auth.uid() = p.clinician_id)));
drop policy if exists chat_messages_insert_own on public.chat_messages;
create policy chat_messages_insert_own on public.chat_messages for insert to public
    with check (exists (select 1 from public.patients p where p.id = chat_messages.patient_id
                        and (auth.uid() = p.user_id or auth.uid() = p.clinician_id)));
grant execute on function public.persist_workflow_atomic(jsonb) to authenticated;

-- 2. Phase 9 reversed (the added actor_id / created_by columns and their values are kept).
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
"""

ROLLBACK1_PHASE7 = """
-- Phase 7 rules reversed (the medication date columns, their values and the date check are kept).
drop policy if exists medications_update on public.medications;
do $$
declare t text;
begin
    foreach t in array array['conditions', 'allergies', 'medications', 'metric_readings'] loop
        execute format('drop policy if exists %I on public.%I', t || '_delete', t);
    end loop;
end $$;
-- Phase 8 (caregiver tables), phase 2 (consent columns, idempotency column and index, persist_workflow_atomic, notifications)
-- are KEPT: removing them would delete data, and with the old rules restored nothing in the app uses them.
"""


def rollback2() -> str:
    return (header("ROLLBACK STAGE 2 -> back to the state after stage 1 (RE-OPENS direct patient writes)",
                   ["migration_phase9_access_hardening", "migration_phase12_server_controlled_results"],
                   "-- Use only if the new backend cannot work with stage 2. The backend can stay deployed.")
            + "begin;\n" + guard_and_counts("ROLLBACK 2") + ROLLBACK2_BODY + counts_check("ROLLBACK 2")
            + "\ncommit;\n\nnotify pgrst, 'reload schema';\n")


def rollback1() -> str:
    legacy_needed = [l for l in LEGACY if not l.startswith(("knowledge_chunks", "chat_messages", "symptom_assessments"))]
    return (header("ROLLBACK STAGE 1 -> back to the live rules read on 2026-12-20 (keeps added columns/tables and data)",
                   ["migration_phase10_performance", "migration_phase7_history", "rollback_live_baseline_alignment"],
                   "-- Run 80_rollback_stage2.sql FIRST if stage 2 was applied. Use only with the OLD backend deployed again:\n"
                   "-- this re-opens the profile-role and self-clinician holes.")
            + "begin;\n" + guard_and_counts("ROLLBACK 1")
            + """
do $pre$
begin
    if exists (select 1 from pg_trigger where tgname = 'patients_guard_access' and not tgisinternal) then
        raise exception 'ROLLBACK 1: STOPPED, stage 2 is still applied; run 80_rollback_stage2.sql first. Nothing was changed.';
    end if;
    if not exists (select 1 from pg_tables where schemaname = 'public' and tablename = 'caregiver_links') then
        raise exception 'ROLLBACK 1: STOPPED, stage 1 was never applied here; there is nothing to roll back. Nothing was changed.';
    end if;
end $pre$;
"""
            + "\n-- >>>>> rollback_phase10_performance.sql\n" + body("rollback_phase10_performance") + "-- <<<<<\n"
            + ROLLBACK1_PHASE7
            + "\n-- >>>>> rollback_live_baseline_alignment.sql\n" + body("rollback_live_baseline_alignment") + "-- <<<<<\n"
            + counts_check("ROLLBACK 1")
            + f"""
do $check$
declare missing text;
begin
    select string_agg(x, ', ') into missing from unnest(array[{q(legacy_needed)}]) x
    where not exists (select 1 from pg_policies where schemaname = 'public' and tablename || ':' || policyname = x);
    if missing is not null then raise exception 'ROLLBACK 1: STOPPED, legacy policies not restored: %', missing; end if;
end $check$;

commit;

notify pgrst, 'reload schema';
""")


def preflight() -> str:
    counts = ",\n        ".join(f"'{t}', (select count(*) from public.{t})" for t in LIVE_TABLES)
    return f"""-- PRE-FLIGHT (read-only). Run before each stage and keep the output. Changes nothing.
-- GENERATED by backend/scripts/build_live_package.py.
select jsonb_build_object(
    'database', current_database(),
    'server_version', current_setting('server_version'),
    'row_counts', jsonb_build_object(
        {counts}),
    'auth_users', (select count(*) from auth.users),
    'auth_users_unconfirmed', (select count(*) from auth.users where email_confirmed_at is null),
    'storage_buckets', (select count(*) from storage.buckets),
    'storage_objects', (select count(*) from storage.objects),
    'workflow_persist_states', (select coalesce(jsonb_object_agg(coalesce(s, 'missing'), n), '{{}}')
                                from (select result_json->>'persist_state' s, count(*) n from public.workflows group by 1) x),
    'unknown_policies', (select coalesce(jsonb_agg(tablename || ':' || policyname), '[]') from pg_policies
                         where schemaname = 'public' and (tablename || ':' || policyname) not in ({q(KNOWN)})),
    'stage', case
        when exists (select 1 from pg_trigger where tgname = 'patients_guard_access' and not tgisinternal) then 'stage 2 applied'
        when exists (select 1 from pg_tables where schemaname = 'public' and tablename = 'caregiver_links') then 'stage 1 applied'
        else 'not migrated' end,
    'write_policies_on_protected_tables', (select coalesce(jsonb_agg(tablename || ':' || policyname || ' ' || cmd order by 1), '[]')
        from pg_policies where schemaname = 'public' and tablename in ({q(PROTECTED)}) and cmd in ('INSERT', 'UPDATE', 'DELETE', 'ALL')),
    'signed_in_write_rights', (select coalesce(jsonb_agg(t || ' ' || p order by 1), '[]')
        from unnest(array[{q(PROTECTED)}]) t, unnest(array['INSERT', 'UPDATE', 'DELETE']) p
        where has_table_privilege('authenticated', 'public.' || t, p)),
    'profile_update_rules', (select coalesce(jsonb_agg(policyname), '[]') from pg_policies
        where schemaname = 'public' and tablename = 'profiles' and cmd in ('UPDATE', 'ALL')),
    'other_sessions_in_transaction', (select count(*) from pg_stat_activity
        where datname = current_database() and pid <> pg_backend_pid() and state like 'idle in transaction%'),
    'longest_running_query_seconds', (select coalesce(max(extract(epoch from now() - query_start))::int, 0) from pg_stat_activity
        where datname = current_database() and pid <> pg_backend_pid() and state = 'active')
) as preflight;
"""


FILES = {"00_preflight_readonly.sql": preflight, "10_stage1_alignment_additive.sql": stage1,
         "20_stage2_lockdown.sql": stage2, "30_postcheck_readonly.sql": preflight,
         "80_rollback_stage2.sql": rollback2, "90_rollback_stage1.sql": rollback1}


def main() -> int:
    check = "--check" in sys.argv
    OUT.mkdir(exist_ok=True)
    stale = []
    for name, make in FILES.items():
        text = make()
        if name == "30_postcheck_readonly.sql":
            text = text.replace("-- PRE-FLIGHT (read-only). Run before each stage", "-- POST-CHECK (read-only). Run after each stage")
        path = OUT / name
        if check:
            if not path.exists() or path.read_text() != text:
                stale.append(name)
        else:
            path.write_text(text)
    if stale:
        print("out of date, run build_live_package.py:", ", ".join(stale))
        return 1
    print("checked" if check else f"wrote {len(FILES)} files to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
