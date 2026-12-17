-- Access-rule checks. Any failed expectation raises and stops the script.
\set ON_ERROR_STOP on
insert into auth.users values ('00000000-0000-0000-0000-00000000000a'), ('00000000-0000-0000-0000-00000000000b'),
                              ('00000000-0000-0000-0000-00000000000c');
insert into profiles values ('00000000-0000-0000-0000-00000000000c', 'Dr C', 'clinician');
insert into profiles values ('00000000-0000-0000-0000-00000000000a', 'A', 'patient'),
                            ('00000000-0000-0000-0000-00000000000b', 'B', 'patient');
insert into patients (id, full_name, user_id, clinician_id) values
  ('10000000-0000-0000-0000-000000000001', 'A', '00000000-0000-0000-0000-00000000000a', '00000000-0000-0000-0000-00000000000c');
insert into workflows (id, patient_id, status, result_json) values
  ('20000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001', 'completed', '{"persist_state":"complete"}');
insert into actions (patient_id, workflow_id, action_type, status, requires_human_approval) values
  ('10000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000001', 'x', 'pending_approval', true);
insert into audit_events (patient_id, event) values ('10000000-0000-0000-0000-000000000001', 'e');

set role authenticated;
do $$
declare n int; denied boolean;
  pid constant uuid := '10000000-0000-0000-0000-000000000001';
begin
  -- another patient sees and writes nothing
  perform set_config('test.uid', '00000000-0000-0000-0000-00000000000b', false);
  select count(*) into n from patients;      assert n = 0, 'stranger sees patients';
  select count(*) into n from workflows;     assert n = 0, 'stranger sees workflows';
  select count(*) into n from audit_events;  assert n = 0, 'stranger sees audit';
  delete from metric_readings; get diagnostics n = row_count; assert n = 0, 'stranger deleted readings';
  denied := false;
  begin insert into metric_readings (patient_id, metric, value) values (pid, 'm', 1);
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'stranger wrote a reading';
  denied := false;
  begin update profiles set role = 'clinician' where id = auth.uid(); get diagnostics n = row_count; denied := n = 0;
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'self-promotion to clinician';

  -- the patient
  perform set_config('test.uid', '00000000-0000-0000-0000-00000000000a', false);
  select count(*) into n from patients; assert n = 1, 'patient cannot see own record';
  insert into metric_readings (patient_id, metric, value) values (pid, 'm', 1);
  insert into chat_messages (patient_id, role, content) values (pid, 'user', 'hi');
  update actions set status = 'executed', approved_by = auth.uid(); get diagnostics n = row_count;
  assert n = 0, 'patient approved an action';
  delete from audit_events; get diagnostics n = row_count; assert n = 0, 'audit log was deletable';
  delete from agent_event_log; delete from actions; get diagnostics n = row_count; assert n = 0, 'completed run altered';

  insert into medications (patient_id, name, started_on) values (pid, 'med', '2026-01-01');
  update medications set stopped_on = '2026-02-01', active = false; get diagnostics n = row_count;
  assert n = 1, 'patient could not record a stop date';
  denied := false;
  begin update medications set stopped_on = '2025-01-01';
  exception when check_violation then denied := true; end;
  assert denied, 'stop date before start date was accepted';
  perform set_config('test.uid', '00000000-0000-0000-0000-00000000000b', false);
  update medications set active = true; get diagnostics n = row_count; assert n = 0, 'stranger changed a medicine';

  -- the treating clinician
  perform set_config('test.uid', '00000000-0000-0000-0000-00000000000c', false);
  select count(*) into n from metric_readings; assert n = 1, 'clinician cannot see readings';
  update actions set status = 'executed', approved_by = auth.uid(); get diagnostics n = row_count;
  assert n = 1, 'clinician could not approve';
  select count(*) into n from notifications; assert n = 0, 'outbox readable by a user';
end $$;
reset role;
