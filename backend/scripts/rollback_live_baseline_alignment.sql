-- Rollback for migration_live_baseline_alignment.sql: re-creates, verbatim, every legacy policy that file removed (definitions
-- read from the live project on 2026-12-20, read-only). Run it only if the alignment must be undone. Deletes no data.
-- WARNING: this brings back the weaker rules (a signed-in user may change their own profile role). Prefer fixing forward.
-- It does not remove the new policies by pattern: it removes exactly the ones the alignment created that did not exist before.
begin;
drop policy if exists "Users can view own profile" on public."profiles";
create policy "Users can view own profile" on public."profiles" for select to authenticated
    using ((auth.uid() = id));
drop policy if exists "Users can insert own profile" on public."profiles";
create policy "Users can insert own profile" on public."profiles" for insert to authenticated
    with check ((auth.uid() = id));
drop policy if exists "Users can update own profile" on public."profiles";
create policy "Users can update own profile" on public."profiles" for update to authenticated
    using ((auth.uid() = id));
drop policy if exists "patient or clinician can view own alerts" on public."alerts";
create policy "patient or clinician can view own alerts" on public."alerts" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own actions" on public."actions";
create policy "patient or clinician can view own actions" on public."actions" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own alerts" on public."alerts";
create policy "patient or clinician can insert own alerts" on public."alerts" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can update own alerts" on public."alerts";
create policy "patient or clinician can update own alerts" on public."alerts" for update to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))))
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own actions" on public."actions";
create policy "patient or clinician can insert own actions" on public."actions" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can update own actions" on public."actions";
create policy "patient or clinician can update own actions" on public."actions" for update to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))))
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own allergies" on public."allergies";
create policy "patient or clinician can view own allergies" on public."allergies" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "Owner patient or assigned clinician can view" on public."patients";
create policy "Owner patient or assigned clinician can view" on public."patients" for select to authenticated
    using (((auth.uid() = user_id) OR (auth.uid() = clinician_id)));
drop policy if exists "patient or clinician can view own workflows" on public."workflows";
create policy "patient or clinician can view own workflows" on public."workflows" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own allergies" on public."allergies";
create policy "patient or clinician can insert own allergies" on public."allergies" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own conditions" on public."conditions";
create policy "patient or clinician can view own conditions" on public."conditions" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "Owner patient or assigned clinician can update" on public."patients";
create policy "Owner patient or assigned clinician can update" on public."patients" for update to authenticated
    using (((auth.uid() = user_id) OR (auth.uid() = clinician_id)));
drop policy if exists "patient or clinician can insert own workflows" on public."workflows";
create policy "patient or clinician can insert own workflows" on public."workflows" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own conditions" on public."conditions";
create policy "patient or clinician can insert own conditions" on public."conditions" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own medications" on public."medications";
create policy "patient or clinician can view own medications" on public."medications" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own audit_events" on public."audit_events";
create policy "patient or clinician can view own audit_events" on public."audit_events" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own medications" on public."medications";
create policy "patient or clinician can insert own medications" on public."medications" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own observations" on public."observations";
create policy "patient or clinician can view own observations" on public."observations" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own audit_events" on public."audit_events";
create policy "patient or clinician can insert own audit_events" on public."audit_events" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own observations" on public."observations";
create policy "patient or clinician can insert own observations" on public."observations" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "Users can insert as their own patient or clinician role" on public."patients";
create policy "Users can insert as their own patient or clinician role" on public."patients" for insert to authenticated
    with check (((auth.uid() = user_id) OR (auth.uid() = clinician_id)));
drop policy if exists "patient or clinician can view own agent_event_log" on public."agent_event_log";
create policy "patient or clinician can view own agent_event_log" on public."agent_event_log" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own metric_readings" on public."metric_readings";
create policy "patient or clinician can view own metric_readings" on public."metric_readings" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own agent_event_log" on public."agent_event_log";
create policy "patient or clinician can insert own agent_event_log" on public."agent_event_log" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own metric_readings" on public."metric_readings";
create policy "patient or clinician can insert own metric_readings" on public."metric_readings" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can view own longitudinal_metrics" on public."longitudinal_metrics";
create policy "patient or clinician can view own longitudinal_metrics" on public."longitudinal_metrics" for select to authenticated
    using ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
drop policy if exists "patient or clinician can insert own longitudinal_metrics" on public."longitudinal_metrics";
create policy "patient or clinician can insert own longitudinal_metrics" on public."longitudinal_metrics" for insert to authenticated
    with check ((patient_id IN ( SELECT patients.id
   FROM patients
  WHERE ((auth.uid() = patients.user_id) OR (auth.uid() = patients.clinician_id)))));
-- policies the alignment added (none of these existed on the live project before)
drop policy if exists conditions_select on public.conditions;
drop policy if exists conditions_insert on public.conditions;
drop policy if exists allergies_select on public.allergies;
drop policy if exists allergies_insert on public.allergies;
drop policy if exists medications_select on public.medications;
drop policy if exists medications_insert on public.medications;
drop policy if exists longitudinal_metrics_select on public.longitudinal_metrics;
drop policy if exists longitudinal_metrics_insert on public.longitudinal_metrics;
drop policy if exists metric_readings_select on public.metric_readings;
drop policy if exists metric_readings_insert on public.metric_readings;
drop policy if exists observations_select on public.observations;
drop policy if exists observations_insert on public.observations;
drop policy if exists workflows_select on public.workflows;
drop policy if exists workflows_insert on public.workflows;
drop policy if exists agent_event_log_select on public.agent_event_log;
drop policy if exists agent_event_log_insert on public.agent_event_log;
drop policy if exists audit_events_select on public.audit_events;
drop policy if exists audit_events_insert on public.audit_events;
drop policy if exists actions_select on public.actions;
drop policy if exists actions_insert on public.actions;
drop policy if exists alerts_select on public.alerts;
drop policy if exists alerts_insert on public.alerts;
drop policy if exists workflows_update on public.workflows;
drop policy if exists actions_update on public.actions;
drop policy if exists alerts_update on public.alerts;
drop policy if exists agent_event_log_delete on public.agent_event_log;
drop policy if exists actions_delete on public.actions;
drop policy if exists observations_delete_report on public.observations;
drop policy if exists profiles_select_own on public.profiles;
drop policy if exists profiles_insert_own on public.profiles;
drop policy if exists patients_select on public.patients;
drop policy if exists patients_insert on public.patients;
drop policy if exists patients_update on public.patients;
-- audit_events.workflow_id is left nullable: re-adding NOT NULL fails once any audit row without a workflow exists and the app needs those rows.
-- The two helper functions and the two created_at columns are left in place on purpose: removing them is not needed to restore the old rules,
-- and dropping a column would lose its values.
commit;
