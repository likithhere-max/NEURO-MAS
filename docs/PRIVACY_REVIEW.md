# Caregiver and notification privacy review

**Code audit: done (2026-12-12). Human privacy review: NOT DONE.**

## What the code does (tested)
| Topic | Behaviour | Test |
|---|---|---|
| Consent | Only the patient can invite; needs consent, a one-time code and the invited e-mail; expires in 7 days | `rls_checks_caregivers.sql` |
| Boundaries | Caregivers have no table access; one function returns a short list by permission | same |
| Alert detail | `minimal` by default; `full` needs `records`; checked in database and server | `test_caregivers.py` |
| Revocation | Immediate, permanent, stops pending retries | same |
| Messages | No patient name, condition, medicine or workflow id in caregiver e-mail; "urgent" is kept | same |
| Outbox | Stores user ids, not addresses; audit holds ids and states only | `test_notification_dispatch.py` |
| Audit | Invite, accept, change, revoke, view, messages, emergency-contact changes | database checks |
| Logs | No exception text | `test_deployment_and_security.py` |

## Questions for the reviewer
- [ ] `monitoring` shows medicine names and 90 days of readings; `records` adds conditions and allergies. Too much for any role?
- [ ] "Urgent" in an e-mail subject reveals that something is wrong to anyone who sees the inbox. Acceptable?
- [ ] A clinician can add or delete a patient's emergency contacts without the patient's confirmation. Acceptable?
- [ ] A clinician can see which caregivers are invited, including e-mail addresses. Acceptable?
- [ ] Identifier masking before Gemini cannot remove every identifier from free text. Is consent wording enough?
      Since 22 Dec 2026 the code needs the patient's own consent for every AI call (not yet deployed; production still
      sends text without it). The wording is in `app/core/consent.py` and has not had a legal review.
- [ ] Retention: how long are audit events, chat messages and reports kept, and who can delete them?
- [ ] Access tokens stay valid until they expire (about an hour) after a password change. Acceptable?

Reviewer: ______  Role: ______  Date: ______  Decision: ______
