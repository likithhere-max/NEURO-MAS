-- After migration_phase12: patients and clinicians can read but not write the result tables; the server (service role)
-- can; the clinician-only updates still work. Any failed expectation raises and stops the script.
\set ON_ERROR_STOP on
do $$
declare n int; denied boolean; t text; q text;
  pid constant uuid := '10000000-0000-0000-0000-000000000001';
  wid constant uuid := '20000000-0000-0000-0000-000000000001';
  patient constant text := '00000000-0000-0000-0000-00000000000a';
  clinician constant text := '00000000-0000-0000-0000-00000000000c';
begin
  -- one alert for the checks, created as the server
  insert into alerts (id, patient_id, severity, reason) values ('30000000-0000-0000-0000-000000000001', pid, 'high', 'seed');
  insert into actions (id, patient_id, workflow_id, action_type, status, requires_human_approval)
    values ('40000000-0000-0000-0000-000000000001', pid, wid, 'x', 'pending_approval', true);
  for who in 1..2 loop
    perform set_config('test.uid', case who when 1 then patient else clinician end, false);
    set local role authenticated;
    -- reading still works
    select count(*) into n from workflows where patient_id = pid; assert n = 1, 'cannot read workflow';
    select count(*) into n from audit_events where patient_id = pid; assert n >= 1, 'cannot read audit';
    -- every direct write is refused
    foreach q in array array[
      format($f$insert into workflows (id, patient_id, status, result_json) values (gen_random_uuid(), %L, 'completed', '{}')$f$, pid),
      format($f$update workflows set result_json = '{"forged":true}' where id = %L$f$, wid),
      format($f$delete from workflows where id = %L$f$, wid),
      format($f$insert into agent_event_log (workflow_id, patient_id, agent_name, status) values (%L, %L, 'risk', 'ok')$f$, wid, pid),
      format($f$delete from agent_event_log where patient_id = %L$f$, pid),
      format($f$insert into audit_events (patient_id, event) values (%L, 'forged')$f$, pid),
      format($f$update audit_events set event = 'x' where patient_id = %L$f$, pid),
      format($f$insert into symptom_assessments (patient_id, free_text) values (%L, 'forged')$f$, pid),
      format($f$update symptom_assessments set free_text = 'x' where patient_id = %L$f$, pid),
      format($f$insert into chat_messages (patient_id, role, content) values (%L, 'assistant', 'forged answer')$f$, pid),
      format($f$insert into actions (patient_id, workflow_id, action_type, status) values (%L, %L, 'x', 'proposed')$f$, pid, wid),
      format($f$insert into alerts (patient_id, severity, reason) values (%L, 'low', 'forged')$f$, pid)
    ] loop
      denied := false;
      begin execute q;
        get diagnostics n = row_count; denied := (n = 0);   -- a write that touches no row is also a refusal
      exception when insufficient_privilege then denied := true; end;
      assert denied, 'direct write was allowed: ' || q;
    end loop;
    reset role;
  end loop;

  -- the treating clinician can still acknowledge an alert and approve an action; the patient cannot
  perform set_config('test.uid', patient, false); set local role authenticated;
  update alerts set status = 'acknowledged' where patient_id = pid; get diagnostics n = row_count;
  assert n = 0, 'patient acknowledged an alert';
  update actions set status = 'approved' where id = '40000000-0000-0000-0000-000000000001'; get diagnostics n = row_count;
  assert n = 0, 'patient changed an action';
  reset role;
  perform set_config('test.uid', clinician, false); set local role authenticated;
  update alerts set status = 'acknowledged' where id = '30000000-0000-0000-0000-000000000001'; get diagnostics n = row_count;
  assert n = 1, 'clinician cannot acknowledge';
  update actions set status = 'approved', approved_by = auth.uid() where id = '40000000-0000-0000-0000-000000000001';
  get diagnostics n = row_count; assert n = 1, 'clinician cannot approve';
  reset role;

  -- the all-or-nothing save function is closed to users
  denied := false;
  set local role authenticated;
  begin perform public.persist_workflow_atomic('{}'::jsonb);
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'user can call persist_workflow_atomic';
  reset role;

  -- the server can write, and supplies the actor of an audit entry itself; a user login still cannot choose it
  insert into audit_events (patient_id, event, actor_id) values (pid, 'server_written', patient::uuid);
  select count(*) into n from audit_events where event = 'server_written' and actor_id = patient::uuid;
  assert n = 1, 'server could not set the actor';
  raise notice 'server-controlled result checks passed';
end $$;
