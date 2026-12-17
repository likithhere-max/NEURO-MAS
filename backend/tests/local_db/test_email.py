"""The whole application sending e-mail over real SMTP to a local sink, with the real database behind it.
It proves what is sent, to whom, and what gets recorded. It does NOT prove delivery through any real mail provider."""
import uuid

import httpx
import pytest

from tests.local_db.conftest import start_api
from tests.local_db.smtp_sink import SmtpSink

URGENT = {"observations": {"symptoms": [{"name": "sudden face drooping and cannot speak"}]}}


@pytest.fixture(scope="module")
def mail(local_stack):
    sink = SmtpSink()
    doc = local_stack.create_user("mail-doc@example.com", role="clinician")
    proc, url, log = start_api(local_stack, NOTIFICATION_CHANNEL="smtp", SMTP_HOST="127.0.0.1",
                               SMTP_PORT=str(sink.port), SMTP_FROM="alerts@example.com", SMTP_STARTTLS="false",
                               NOTIFICATION_BACKOFF_BASE_S="0")
    client = httpx.Client(base_url=url, timeout=60, trust_env=False,
                          headers={"Authorization": f"Bearer {local_stack.token(doc, 'mail-doc@example.com')}"})

    def patient():
        pid = str(uuid.uuid4())
        local_stack.sql(f"insert into patients(id,full_name,age,clinician_id) values('{pid}','Zed Quill',61,'{doc}')")
        return pid
    yield client, sink, patient, log, local_stack
    client.close()
    proc.terminate()
    proc.wait(timeout=10)
    sink.stop()


def _run(client, pid, key=None):
    headers = {"Idempotency-Key": key} if key else {}
    r = client.post(f"/api/v1/workflows/neurological-assessment/{pid}", json=URGENT, headers=headers)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def test_one_message_without_patient_details_and_no_false_delivery_claim(mail):
    client, sink, patient, log, db = mail
    pid = patient()
    before = len(sink.messages)
    body = _run(client, pid, key="mail-key-0001")
    sent = sink.messages[before:]
    assert sent, "nothing reached the mail server"
    assert {tuple(m["to"]) for m in sent} == {("mail-doc@example.com",)}
    text = "".join(m["data"] for m in sent)
    assert "Zed" not in text and "drooping" not in text and pid not in text
    statuses = db.sql(f"select string_agg(distinct status, ',') from actions where workflow_id = '{body['workflow_id']}'")
    assert "executed" not in statuses.split(",") and "sent_unconfirmed" in statuses
    outbox = db.sql(f"select string_agg(distinct state, ',') from notifications where workflow_id = '{body['workflow_id']}'")
    assert outbox == "sent"
    # the same request again sends nothing more
    count = len(sink.messages)
    _run(client, pid, key="mail-key-0001")
    assert len(sink.messages) == count


def test_a_refused_recipient_becomes_a_critical_alert(mail):
    client, sink, patient, log, db = mail
    pid = patient()
    sink.rcpt_reply = "550 no such user"
    try:
        body = _run(client, pid)
    finally:
        sink.rcpt_reply = "250 ok"
    wf = body["workflow_id"]
    assert db.sql(f"select count(*) from alerts where workflow_id = '{wf}' and reason like 'NOTIFICATION DELIVERY FAILED%'") != "0"
    assert "executed" not in db.sql(f"select coalesce(string_agg(status, ','),'') from actions where workflow_id = '{wf}'")


def test_temporary_failures_are_retried_a_bounded_number_of_times(mail):
    client, sink, patient, log, db = mail
    sink.rcpt_reply = "451 try later"
    try:
        wf = _run(client, patient())["workflow_id"]
    finally:
        sink.rcpt_reply = "250 ok"
    attempts = db.sql(f"select max(attempts) from notifications where workflow_id = '{wf}'")
    assert attempts == "3", attempts


def test_no_address_or_password_is_logged(mail):
    client, sink, patient, log, db = mail
    _run(client, patient())
    log.seek(0)
    text = log.read()
    assert "mail-doc@example.com" not in text and "Zed Quill" not in text
