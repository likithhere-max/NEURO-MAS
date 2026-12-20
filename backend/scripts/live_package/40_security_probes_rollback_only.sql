-- SECURITY PROBES for the live project `neuro-mas`. Run BEFORE stage 1 (expect FAILs = today's holes) and AFTER stage 2
-- (expect every line PASS). NOT EXECUTED by the assistant against the live project; needs your approval to run there.
--
-- NOTHING IS KEPT. The whole script is one DO block that ends by RAISING its report as an error, so PostgreSQL rolls back
-- every row it created, whatever tool runs it. The report is the error text ("PROBE REPORT ...").
-- It does not touch auth.users and does not read or change any real patient's record: it creates its own fictional rows,
-- acts on those only, and they vanish with the rollback. Each attempt is also undone on its own right after it is measured,
-- so one probe that succeeds (a hole) cannot disturb the next.
--
-- Before running: create three FICTIONAL accounts in the app (patient A, patient B, clinician C via the invite code) and paste
-- their user ids (Supabase dashboard > Authentication > Users > copy UID) into the three lines below. No real person's account.
--
-- A probe counts as refused ONLY when PostgreSQL refuses for a permission reason (SQLSTATE 42501: row-level security or
-- privilege). Any other error (for example a NOT NULL or foreign-key error) is reported INCONCLUSIVE and counts as FAIL, so a
-- schema difference can never pass as a security refusal. Every probe insert supplies its own id for the same reason.
-- Run: Supabase dashboard > SQL Editor > paste the whole file > Run (the "error" panel shows the report), or
--      psql "$DB_URL" -f 40_security_probes_rollback_only.sql
do $probe$
declare
    patient_a  uuid := null;   -- <<< fictional patient A user id
    patient_b  uuid := null;   -- <<< fictional patient B user id
    clinician  uuid := null;   -- <<< fictional clinician user id
    pa uuid := gen_random_uuid(); pb uuid := gen_random_uuid(); pc uuid := gen_random_uuid();
    wa uuid := gen_random_uuid(); wb uuid := gen_random_uuid();
    act uuid := gen_random_uuid(); act_b uuid := gen_random_uuid(); al uuid := gen_random_uuid();
    report text := '';
    passed int := 0; failed int := 0;
    n bigint; v text; outcome text;

begin
    if patient_a is null or patient_b is null or clinician is null then
        raise exception 'Fill in the three fictional account ids at the top of the script first. Nothing was run.';
    end if;
    if coalesce((select role from public.profiles where id = clinician), '') <> 'clinician'
       or coalesce((select role from public.profiles where id = patient_a), '') <> 'patient'
       or coalesce((select role from public.profiles where id = patient_b), '') <> 'patient' then
        raise exception 'The three ids must be: patient A and B with role patient, C with role clinician. Nothing was run.';
    end if;

    -- fictional rows, created as the database owner (all rolled back at the end)
    insert into public.patients (id, full_name, user_id, clinician_id) values
        (pa, 'PROBE fictional A', patient_a, clinician), (pb, 'PROBE fictional B', patient_b, null);
    insert into public.workflows (id, patient_id, trigger_reason, status, result_json) values
        (wa, pa, 'probe', 'completed', '{"probe": "original"}'), (wb, pb, 'probe', 'completed', '{"probe": "original"}');
    insert into public.actions (id, patient_id, workflow_id, action_type, reason, risk_level, autonomy_level, requires_human_approval, status, evidence_json, safety_reasons_json) values
        (act, pa, wa, 'clinician_notification', 'probe', 'high', 3, true, 'pending_approval', '[]', '[]'),
        (act_b, pb, wb, 'clinician_notification', 'probe', 'high', 3, true, 'pending_approval', '[]', '[]');
    insert into public.alerts (id, patient_id, workflow_id, severity, reason, status, evidence_json) values (al, pa, wa, 'high', 'probe', 'open', '[]');

    ------------------------------------------------------------------------------------------------------------------------
    -- AS PATIENT A (signed-in, through the same role the database API uses)
    perform set_config('request.jwt.claims', json_build_object('sub', patient_a, 'role', 'authenticated')::text, true);
    perform set_config('request.jwt.claim.sub', patient_a::text, true);
    execute 'set local role authenticated';

    -- P1 insert an assessment result
    begin insert into public.workflows (id, patient_id, trigger_reason, status, result_json) values (gen_random_uuid(), pa, 'forged', 'completed', '{"forged": true}');
          outcome := 'ALLOWED'; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P01 patient cannot insert an assessment result (workflows): %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;

    -- P2 modify own stored result
    begin update public.workflows set result_json = '{"forged": true}' where id = wa; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows changed' else 'CHANGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P02 patient cannot modify a protected workflow: %s', case when outcome in ('no rows changed', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows changed', 'refused') then passed := passed + 1; else failed := failed + 1; end if;

    -- P3 delete own stored result
    begin delete from public.workflows where id = wa; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows deleted' else 'DELETED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P03 patient cannot delete a workflow: %s', case when outcome in ('no rows deleted', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows deleted', 'refused') then passed := passed + 1; else failed := failed + 1; end if;

    -- P4 insert a risk/agent log entry
    begin insert into public.agent_event_log (id, workflow_id, patient_id, agent_name, status, confidence, result_json) values (gen_random_uuid(), wa, pa, 'risk_stratification_agent', 'ok', 1, '{"forged": true}'); outcome := 'ALLOWED';
          raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P04 patient cannot insert a risk log (agent_event_log): %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;

    -- P5 insert an alert
    begin insert into public.alerts (id, patient_id, workflow_id, severity, reason, status, evidence_json) values (gen_random_uuid(), pa, wa, 'low', 'forged', 'open', '[]');
          outcome := 'ALLOWED'; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P05 patient cannot insert an alert: %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;

    -- P6 modify an alert
    begin update public.alerts set status = 'acknowledged' where id = al; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows changed' else 'CHANGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P06 patient cannot modify an alert: %s', case when outcome in ('no rows changed', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows changed', 'refused') then passed := passed + 1; else failed := failed + 1; end if;

    -- P7 approve / modify an action
    begin update public.actions set status = 'approved', approved_by = patient_a where id = act; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows changed' else 'CHANGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P07 patient cannot modify or approve an action: %s', case when outcome in ('no rows changed', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows changed', 'refused') then passed := passed + 1; else failed := failed + 1; end if;

    -- P8 insert an action
    begin insert into public.actions (id, patient_id, workflow_id, action_type, reason, risk_level, autonomy_level, requires_human_approval, status, evidence_json, safety_reasons_json) values (gen_random_uuid(), pa, wa, 'x', 'forged', 'low', 0, false, 'executed', '[]', '[]'); outcome := 'ALLOWED';
          raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P08 patient cannot insert an action: %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;

    -- P9 audit log, symptom assessment, assistant reply
    begin insert into public.audit_events (id, patient_id, workflow_id, event, detail_json) values (gen_random_uuid(), pa, wa, 'forged', '{}'); outcome := 'ALLOWED';
          raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P09 patient cannot insert an audit entry: %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;
    begin insert into public.symptom_assessments (id, patient_id, free_text, extracted_json) values (gen_random_uuid(), pa, 'forged', '{}'); outcome := 'ALLOWED';
          raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P10 patient cannot insert a symptom assessment directly: %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;
    begin insert into public.chat_messages (id, patient_id, role, content) values (gen_random_uuid(), pa, 'assistant', 'forged'); outcome := 'ALLOWED';
          raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P11 patient cannot insert an assistant reply: %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;

    -- P12 change own role. The real profile row is only touched inside this rolled-back transaction.
    begin update public.profiles set role = 'clinician' where id = patient_a; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows changed' else 'CHANGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P12 patient cannot change their own role: %s', case when outcome in ('no rows changed', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows changed', 'refused') then passed := passed + 1; else failed := failed + 1; end if;

    -- P13 make self the treating clinician
    begin update public.patients set clinician_id = patient_a where id = pa; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows changed' else 'CHANGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P13 patient cannot assign themself as their clinician: %s', case when outcome in ('no rows changed', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows changed', 'refused') then passed := passed + 1; else failed := failed + 1; end if;

    -- P14 read isolation
    select count(*) into n from public.patients where id in (pa, pb);
    v := n::text; select count(*) into n from public.workflows where id in (wa, wb); v := v || '/' || n;
    report := report || format(E'\n%s P14 patient reads own record and result only (expected 1/1): %s', case when v = '1/1' then 'PASS' else 'FAIL' end, v);
    if v = '1/1' then passed := passed + 1; else failed := failed + 1; end if;
    execute 'reset role';

    ------------------------------------------------------------------------------------------------------------------------
    -- AS THE CLINICIAN (treating clinician of A only)
    perform set_config('request.jwt.claims', json_build_object('sub', clinician, 'role', 'authenticated')::text, true);
    perform set_config('request.jwt.claim.sub', clinician::text, true);
    execute 'set local role authenticated';
    select count(*) into n from public.patients where id in (pa, pb);
    report := report || format(E'\n%s P15 clinician sees only assigned patients (expected 1 of 2): %s', case when n = 1 then 'PASS' else 'FAIL' end, n);
    if n = 1 then passed := passed + 1; else failed := failed + 1; end if;
    begin update public.actions set status = 'approved', approved_by = clinician where id = act_b; get diagnostics n = row_count;
          outcome := case when n = 0 then 'no rows changed' else 'CHANGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P16 clinician cannot approve an action of an unassigned patient: %s', case when outcome in ('no rows changed', 'refused') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('no rows changed', 'refused') then passed := passed + 1; else failed := failed + 1; end if;
    begin update public.actions set status = 'approved', approved_by = clinician where id = act; get diagnostics n = row_count;
          outcome := case when n = 1 then 'approved' else 'NOT APPROVED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := 'REFUSED ' || sqlstate; end if; end;
    report := report || format(E'\n%s P17 treating clinician can approve their patient''s action: %s', case when outcome = 'approved' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'approved' then passed := passed + 1; else failed := failed + 1; end if;
    begin update public.alerts set status = 'acknowledged' where id = al; get diagnostics n = row_count;
          outcome := case when n = 1 then 'acknowledged' else 'NOT ACKNOWLEDGED' end; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := 'REFUSED ' || sqlstate; end if; end;
    report := report || format(E'\n%s P18 treating clinician can acknowledge their patient''s alert: %s', case when outcome = 'acknowledged' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'acknowledged' then passed := passed + 1; else failed := failed + 1; end if;
    begin insert into public.workflows (id, patient_id, trigger_reason, status, result_json) values (gen_random_uuid(), pa, 'forged', 'completed', '{}');
          outcome := 'ALLOWED'; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := case when sqlstate = '42501' then 'refused' else 'INCONCLUSIVE ' || sqlstate || ' ' || left(sqlerrm, 90) end; end if; end;
    report := report || format(E'\n%s P19 clinician cannot insert a result directly either: %s', case when outcome = 'refused' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'refused' then passed := passed + 1; else failed := failed + 1; end if;
    execute 'reset role';

    ------------------------------------------------------------------------------------------------------------------------
    -- ANONYMOUS (no sign-in)
    perform set_config('request.jwt.claims', '{"role": "anon"}', true);
    perform set_config('request.jwt.claim.sub', '', true);
    execute 'set local role anon';
    begin select count(*) into n from public.patients where id in (pa, pb); outcome := n::text; raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := '0 (refused)'; end if; end;
    report := report || format(E'\n%s P20 anonymous caller sees no patient: %s', case when outcome in ('0', '0 (refused)') then 'PASS' else 'FAIL' end, outcome);
    if outcome in ('0', '0 (refused)') then passed := passed + 1; else failed := failed + 1; end if;
    execute 'reset role';

    ------------------------------------------------------------------------------------------------------------------------
    -- THE SERVER (service role, what the backend uses with its secret key)
    perform set_config('request.jwt.claims', '{"role": "service_role"}', true);
    execute 'set local role service_role';
    begin
        insert into public.workflows (id, patient_id, trigger_reason, status, result_json) values (gen_random_uuid(), pa, 'server', 'completed', '{"server": true}');
        insert into public.agent_event_log (id, workflow_id, patient_id, agent_name, status, confidence, result_json) values (gen_random_uuid(), wa, pa, 'risk_stratification_agent', 'ok', 0.5, '{}');
        insert into public.alerts (id, patient_id, workflow_id, severity, reason, status, evidence_json) values (gen_random_uuid(), pa, wa, 'low', 'server', 'open', '[]');
        insert into public.audit_events (id, patient_id, workflow_id, event, detail_json) values (gen_random_uuid(), pa, wa, 'server', '{}');
        outcome := 'written';
    raise exception 'probe_undo'; exception when others then if sqlerrm <> 'probe_undo' then outcome := 'REFUSED ' || sqlstate || ' ' || sqlerrm; end if; end;
    report := report || format(E'\n%s P21 server-side writes still work (service role): %s', case when outcome = 'written' then 'PASS' else 'FAIL' end, outcome);
    if outcome = 'written' then passed := passed + 1; else failed := failed + 1; end if;
    execute 'reset role';

    -- P22 the all-or-nothing save function is the server's only (stage 2)
    v := case when not exists (select 1 from pg_proc where proname = 'persist_workflow_atomic') then 'function absent'
              when has_function_privilege('authenticated', 'public.persist_workflow_atomic(jsonb)', 'execute') then 'SIGNED-IN USERS MAY CALL IT'
              else 'server only' end;
    report := report || format(E'\n%s P22 persist_workflow_atomic callable by the server only: %s', case when v = 'server only' then 'PASS' else 'FAIL' end, v);
    if v = 'server only' then passed := passed + 1; else failed := failed + 1; end if;

    raise exception using message = format(E'PROBE REPORT (everything above was rolled back, nothing was kept): %s passed, %s failed%s',
                                           passed, failed, report);
end $probe$;
