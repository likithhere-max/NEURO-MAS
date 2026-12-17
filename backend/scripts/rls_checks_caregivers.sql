-- Caregiver access rules. Runs after rls_checks.sql and reuses its patient A (user a), clinician c, stranger b.
\set ON_ERROR_STOP on
insert into auth.users values ('00000000-0000-0000-0000-00000000000d');
insert into conditions (patient_id, disease_id, preferred_name) values ('10000000-0000-0000-0000-000000000001', 'x', 'X');
insert into alerts (patient_id, severity, reason, evidence_json)
    values ('10000000-0000-0000-0000-000000000001', 'critical', 'r', '["secret"]');

set role authenticated;
do $$
declare n int; denied boolean; link uuid; data jsonb;
  pid constant uuid := '10000000-0000-0000-0000-000000000001';
  patient constant text := '00000000-0000-0000-0000-00000000000a';
  doctor constant text := '00000000-0000-0000-0000-00000000000c';
  carer constant text := '00000000-0000-0000-0000-00000000000d';
  stranger constant text := '00000000-0000-0000-0000-00000000000b';
begin
  -- only the patient can invite
  perform set_config('test.uid', doctor, false);
  denied := false;
  begin insert into caregiver_links (patient_id, invite_email, token_hash) values (pid, 'x@y.z', 'h0');
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'clinician invited a caregiver';
  perform set_config('test.uid', stranger, false);
  denied := false;
  begin insert into caregiver_links (patient_id, invite_email, token_hash) values (pid, 'x@y.z', 'h0');
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'stranger invited a caregiver';

  perform set_config('test.uid', patient, false);
  denied := false;
  begin insert into caregiver_links (patient_id, invite_email, token_hash, status, caregiver_user_id)
        values (pid, 'x@y.z', 'h1', 'active', carer::uuid);
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'invitation was created already accepted';
  insert into caregiver_links (patient_id, invite_email, token_hash)
    values (pid, 'Care@Example.test', encode(sha256(convert_to('the-code', 'UTF8')), 'hex')) returning id into link;
  denied := false;
  begin update caregiver_links set caregiver_user_id = stranger::uuid;
  exception when insufficient_privilege then denied := true; end;
  assert denied, 'patient set the caregiver account directly';

  -- before accepting, and with a wrong email or code, there is no access
  perform set_config('test.uid', carer, false);
  perform set_config('test.email', 'other@example.test', false);
  assert caregiver_accept('the-code') is null, 'wrong email accepted';
  perform set_config('test.email', 'care@example.test', false);
  assert caregiver_accept('guess') is null, 'wrong code accepted';
  assert caregiver_shared_data(pid) is null, 'access before accepting';
  assert caregiver_accept('the-code') = link, 'invited caregiver could not accept';
  assert caregiver_accept('the-code') is null, 'code worked twice';

  -- level "alerts": only alerts, without evidence; no table is readable
  data := caregiver_shared_data(pid);
  assert data ? 'alerts' and not data ? 'medications' and not data ? 'conditions', 'alerts level shows too much';
  assert data::text not like '%secret%', 'alert evidence was shared';
  select count(*) into n from patients;        assert n = 0, 'caregiver reads patients';
  select count(*) into n from alerts;          assert n = 0, 'caregiver reads alerts table';
  select count(*) into n from medications;     assert n = 0, 'caregiver reads medications';
  select count(*) into n from chat_messages;   assert n = 0, 'caregiver reads chat';
  select count(*) into n from audit_events;    assert n = 0, 'caregiver reads audit';
  update caregiver_links set permission = 'records'; get diagnostics n = row_count;
  assert n = 0, 'caregiver raised own permission';
  assert caregiver_set_notify(link, 'all'), 'caregiver could not set notifications';

  -- minimum necessary: by default no alert text or severity, and the caregiver cannot raise the detail level
  data := caregiver_shared_data(pid);
  assert data->>'alert_detail' = 'minimal' and not (data->'alerts'->0 ? 'reason')
         and not (data->'alerts'->0 ? 'severity') and data->'alerts'->0 ? 'status', 'default alert shows detail';
  update caregiver_links set alert_detail = 'full'; get diagnostics n = row_count;
  assert n = 0, 'caregiver raised own alert detail';

  perform set_config('test.uid', patient, false);
  update caregiver_links set alert_detail = 'full' where id = link;
  perform set_config('test.uid', carer, false);
  data := caregiver_shared_data(pid);
  assert data->>'alert_detail' = 'summary' and not (data->'alerts'->0 ? 'reason'), 'alert text without records access';

  perform set_config('test.uid', patient, false);
  update caregiver_links set permission = 'records' where id = link;
  perform set_config('test.uid', carer, false);
  data := caregiver_shared_data(pid);
  assert data ? 'medications' and data ? 'conditions', 'records level is missing sections';
  assert data->'alerts'->0->>'reason' = 'r', 'records + full should show the alert text';

  perform set_config('test.uid', stranger, false);
  assert caregiver_shared_data(pid) is null, 'stranger got shared data';
  assert not caregiver_leave(link) and not caregiver_set_notify(link, 'off'), 'stranger changed a link';
  select count(*) into n from caregiver_links; assert n = 0, 'stranger sees links';

  -- revocation is immediate and permanent
  perform set_config('test.uid', patient, false);
  update caregiver_links set status = 'revoked', revoked_at = now() where id = link;
  update caregiver_links set status = 'active' where id = link; get diagnostics n = row_count;
  assert n = 0, 'revoked link was reopened';
  perform set_config('test.uid', carer, false);
  assert caregiver_shared_data(pid) is null, 'revoked caregiver still has access';

  perform set_config('test.uid', patient, false);
  select count(*) into n from audit_events where event like 'caregiver_%';
  assert n >= 6, 'caregiver actions were not audited';
  insert into emergency_contacts (patient_id, name, phone) values (pid, 'N', '1');
  update emergency_contacts set priority = 2 where patient_id = pid;
  delete from emergency_contacts where patient_id = pid;
  select count(*) into n from audit_events where event like 'emergency_contact_%';
  assert n = 3, 'emergency contact changes were not audited';
  assert not exists (select 1 from audit_events where event like 'emergency_contact_%' and detail_json::text like '%"1"%'),
         'phone number written to the audit trail';
  insert into emergency_contacts (patient_id, name, phone) values (pid, 'N', '1');
  perform set_config('test.uid', stranger, false);
  select count(*) into n from emergency_contacts; assert n = 0, 'stranger sees emergency contacts';
end $$;
reset role;
