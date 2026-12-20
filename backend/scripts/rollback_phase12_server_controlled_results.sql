-- Undoes migration_phase12_server_controlled_results.sql: gives users back the (weaker) write rules of phase 9.
-- Use only if the server cannot yet write with its own key. Deletes no data. After this, patients can once more write the
-- result tables directly, so set SERVER_CONTROLLED_RESULTS=false only together with it.
begin;
grant insert, update, delete on public.workflows, public.agent_event_log, public.audit_events, public.symptom_assessments,
      public.chat_messages, public.actions, public.alerts to authenticated;
drop policy if exists actions_update_clinician on public.actions;
drop policy if exists alerts_update_clinician on public.alerts;

drop policy if exists workflows_insert on public.workflows;
drop policy if exists workflows_update on public.workflows;
drop policy if exists agent_event_log_insert on public.agent_event_log;
drop policy if exists agent_event_log_delete on public.agent_event_log;
drop policy if exists audit_events_insert on public.audit_events;
drop policy if exists symptom_assessments_insert_own on public.symptom_assessments;
drop policy if exists chat_messages_insert_own on public.chat_messages;
drop policy if exists actions_insert on public.actions;
drop policy if exists actions_delete on public.actions;
drop policy if exists actions_update on public.actions;
drop policy if exists alerts_insert on public.alerts;
drop policy if exists alerts_update on public.alerts;

create policy workflows_insert on public.workflows for insert with check (public.can_access(patient_id));
create policy workflows_update on public.workflows for update
    using (public.can_access(patient_id)) with check (public.can_access(patient_id));
create policy agent_event_log_insert on public.agent_event_log for insert with check (public.can_access(patient_id));
create policy agent_event_log_delete on public.agent_event_log for delete using (public.can_access(patient_id) and exists (
    select 1 from public.workflows w where w.id = workflow_id and w.result_json->>'persist_state' <> 'complete'));
create policy audit_events_insert on public.audit_events for insert with check (public.can_access(patient_id));
create policy symptom_assessments_insert_own on public.symptom_assessments for insert with check (public.can_access(patient_id));
create policy chat_messages_insert_own on public.chat_messages for insert with check (public.can_access(patient_id));
create policy actions_insert on public.actions for insert with check (
    public.can_access(patient_id) and approved_by is null
    and case when requires_human_approval then status = 'pending_approval' else status in ('proposed', 'executed') end);
create policy actions_delete on public.actions for delete using (public.can_access(patient_id) and exists (
    select 1 from public.workflows w where w.id = workflow_id and w.result_json->>'persist_state' <> 'complete'));
create policy actions_update on public.actions for update
    using (public.is_treating_clinician(patient_id) or (public.can_access(patient_id) and not requires_human_approval))
    with check (public.is_treating_clinician(patient_id)
                or (public.can_access(patient_id) and not requires_human_approval and approved_by is null));
create policy alerts_insert on public.alerts for insert with check (
    public.can_access(patient_id) and status = 'open' and acknowledged_by is null and acknowledged_at is null);
create policy alerts_update on public.alerts for update
    using (public.is_treating_clinician(patient_id)) with check (public.is_treating_clinician(patient_id));

create or replace function public.stamp_actor_id() returns trigger language plpgsql as $$
begin
    new.actor_id := auth.uid();
    return new;
end $$;
grant execute on function public.persist_workflow_atomic(jsonb) to authenticated;
commit;
