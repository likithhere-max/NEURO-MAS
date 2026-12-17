# NEURO-MAS frontend transformation report (2026-12-13)

Status: new design applied to every screen. Release candidate for review, **not** clinically validated and not approved for patient care.
Nothing was committed, pushed, deployed or migrated. No credentials or cloud services were touched.

**Read this first about testing:** browser checks ran the real FastAPI app and the real built frontend, but with an
in-memory database, a fake signed-in user, no email, and no working Gemini (its calls fail and the built-in fallback runs).
Supabase, Gemini and email are **not verified live**.

## 1. Files changed
- Frontend: 37 files modified, 12 new (list: `git status --short -uall`). No new runtime dependency.
- `e2e/run.py`: 9 new browser checks, and the chart check now waits for the chart itself.
- This report and `docs/frontend-screenshots-2026-12-13/`.
- Rollback copy of the frontend as it was: `_claude_transfer/backup-2026-12-13/before-frontend.tar.gz` (outside the repo).

## 2. Pages redesigned (25)
Login, forgot password, reset password, dashboard, patients (new), notifications (new), settings, caregiver view,
patient groups, models, ML lab, and per patient: summary, profile and access, history, reports, assessment, analysis,
disease detail, risk, evidence, next steps, monitoring, motor and voice tests, medications (new), AI assistant.

The three new pages use endpoints that already existed. No endpoint or request format was added or changed.

## 3. Components
- New: AppShell, AuthLayout, BrainIllustration (decorative, labelled as not a scan), icons, ui (header, stat, empty,
  error, loading, avatar); `lib/tokens.json` (colours) and `lib/format.ts`.
- Modified: NavBar, TabNav, AlertCenter, ActionsPanel, CaregiverManager, MedicationHistory, MonitoringPanel,
  NewPasswordFields, PatientContext, ResearchPanel; `lib/api.ts`, `tailwind.config.js`, `globals.css`.

## 4. Problems found and fixed
- **Spiral test: a drawing that started on the centre dot, as instructed, recorded nothing** (this was in the old UI too).
- Failed loads read as "none": medicines, caregivers, alerts, assessment history, saved reports.
- A failed patient load spun forever; creating a patient had no error handling.
- The chat ignored the server's emergency flag.
- Heuristic scores were shown as percentages; one next-steps sentence could read as reassurance.
- No handling of an expired session.

## 5. Tests
| Check | Result |
| --- | --- |
| TypeScript (`tsc --noEmit`) | clean |
| Frontend tests (vitest) | 67 of 67 (43 before this work) |
| Production build | passes |
| `e2e/run.py` browser checks | 23 of 23, no page errors (14 before) |
| `frontend/e2e/smoke.py` (API mocked) | 8 of 8 |
| All routes at 1440 px and 390 px | no sideways scroll, console errors or failed pages (24 routes; disease detail is covered by a browser check) |
| Headings, control names, keyboard search, phone menu | pass; colour contrast is tested against WCAG AA on the palette |

This is not a full accessibility audit: no screen-reader pass was done.

## 6. Known issues
- 19 of the 63 client API methods were not exercised in a browser (see the last column below). Some are not used by any screen.
  Voice and motion recording need real hardware.
- The "analysis pipeline" timeline still shows raw JSON details.
- Patient search filters the full list in the browser, and the server list is one query per patient (slow with many patients).
- Approving an action sets the status "executed"; it means approved, not delivered.
- `agents/status` and the three knowledge endpoints have no sign-in check on the server (they return no patient data).
  Decide whether that is intended.
- Not tested on a real phone, Safari or Firefox.

## 7. Backend work needed (not faked in the UI)
- No way to read allergies on their own (only add), or to read external-AI consent (only set; needs the privacy migration).
- No all-patient reports, pending-review or activity feeds; no audit history, user management or access-status endpoints.
- No data export. Patient records carry no creation date, so there is no "recent patients".
- Live use still needs the pending Supabase migrations and verification of Supabase, Gemini and email.

## 8. Screenshots
`docs/frontend-screenshots-2026-12-13/` (before and after). All names and values in them are test data.

## Integration matrix
All paths are under `/api/v1`. "untyped" means the server declares no response model. "Hit in browser run" means a
successful response was seen in the server log during the browser checks or screenshot run.

| Screen | Action | Endpoint | Request | Response | Sign-in | Who may | Loading / error / empty | Tests | Hit in browser run |
|---|---|---|---|---|---|---|---|---|---|
| /login | Sign in | POST `/auth/login` | LoginRequest | Token | no | public, rate limited | busy button / message / - | smoke (mocked) | no |
| /login | Create account | POST `/auth/signup` | UserCreate | untyped | no | public, rate limited; clinician needs invite code | busy button / message / - | - | no |
| /forgot-password | Send reset link | POST `/auth/forgot-password` | ForgotPasswordIn | untyped | no | public, rate limited | busy / message / - | browser | yes |
| /reset-password | Set new password | POST `/auth/reset-password` | NewPasswordIn | untyped | Bearer token | reset-link token | busy / message / link-required notice | vitest | no |
| /account | Change password | POST `/auth/change-password` | ChangePasswordIn | untyped | Bearer token | signed-in user | busy / message / - | vitest; browser checks the mismatch case only | no |
| /, /patients, header search, /notifications, /models | List and search patients | GET `/patients` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | spinner / retry / 'No patients yet' | vitest | yes |
| /patients | Create patient | POST `/patients` | PatientCreate | PatientOut | Bearer token | any signed-in user; rows limited by database rules (RLS) | busy button / message / - | vitest, browser | yes |
| /patients | Record known condition | POST `/patients/{patient_id}/conditions` | ConditionIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | busy / says which half failed / - | vitest, browser | yes |
| /patient/[id]/* | Open patient | GET `/patients/{patient_id}` | - | PatientOut | Bearer token | any signed-in user; rows limited by database rules (RLS) | spinner / error with retry / - | vitest, browser | yes |
| /, /notifications, header | List alerts | GET `/alerts` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | spinner / retry / 'No open alerts' | vitest, browser | yes |
| /notifications, /patient/[id] | Acknowledge | POST `/alerts/{alert_id}/acknowledge` | AlertAcknowledgeIn | untyped | Bearer token | clinician only (checked in the route) | busy / message / - | vitest, browser | yes |
| /patient/[id] | Approve a proposed action | POST `/alerts/actions/{action_id}/approve` | - | untyped | Bearer token | clinician only (checked in the route) | - / message / 'No actions proposed yet' | backend tests only | yes |
| /patient/[id] | Patient alerts | GET `/patients/{patient_id}/alerts` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / 'unavailable', not 'none' / empty text | vitest | yes |
| /patient/[id] | Timeline | GET `/patients/{patient_id}/timeline` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / error with retry / empty text | browser | yes |
| /patient/[id] | Latest assessment result | GET `/workflows/{workflow_id}` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | spinner / page blocked, says history may exist / empty state | vitest, browser | yes |
| /patient/[id]/history | Assessment history | GET `/workflows/symptom-assessment/{patient_id}/history` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | spinner / page blocked / empty state | vitest | yes |
| /patient/[id]/assessment | Run assessment | POST `/workflows/symptom-assessment/{patient_id}/stream` | SymptomAssessmentIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); external-AI consent gate | per-agent progress / message / - | browser | yes |
| not called by a screen | (fallback client method) | POST `/workflows/symptom-assessment/{patient_id}` | SymptomAssessmentIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - | backend tests | no |
| not called by a screen | - | POST `/workflows/neurological-assessment/{patient_id}` | WorkflowTriggerIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - | backend tests | no |
| /patient/[id]/chat | Load chat | GET `/patients/{patient_id}/chat/history` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / error notice / prompts | vitest, browser | yes |
| /patient/[id]/chat | Send message | POST `/patients/{patient_id}/chat` | ChatMessageIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | typing indicator / failed reply highlighted / - | vitest, browser | yes |
| /, /patient/[id]/longitudinal | Trends | GET `/patients/{patient_id}/monitoring` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | loading / message / 'No readings yet' | browser | yes |
| /patient/[id]/longitudinal | Compare before and after | GET `/patients/{patient_id}/medication-response` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / message / - | backend tests only | no |
| /patient/[id]/longitudinal | Log reading | POST `/patients/{patient_id}/metric-readings` | MetricReadingIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | busy / message / - | browser | yes |
| /patient/[id]/longitudinal | Set baseline | POST `/patients/{patient_id}/longitudinal-metrics` | LongitudinalMetricIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | busy / message / - | browser | yes |
| /, /patient/[id]/reports | Saved reports | GET `/patients/{patient_id}/reports` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / retry / hidden when none | vitest, browser | yes |
| /patient/[id]/reports | Read a report file (OCR) | POST `/patients/{patient_id}/reports/extract` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); rate limited | busy / message / - | browser | yes |
| /patient/[id]/reports | Save ticked values | POST `/patients/{patient_id}/reports` | ReportSaveIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); rate limited | busy / message / - | browser | yes |
| /patient/[id]/medications | List medicines | GET `/patients/{patient_id}/medications` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | loading / warns not to assume none / empty text | vitest, browser | yes |
| /patient/[id]/medications | Add record | POST `/patients/{patient_id}/medications` | MedicationIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / message / - | browser | yes |
| /patient/[id]/medications | Record as stopped | PATCH `/patients/{patient_id}/medications/{medication_id}` | MedicationChangeIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); database migration needed live | - / message / - | browser | yes |
| /patient/[id]/tests | Analyse spiral | POST `/patients/{patient_id}/spiral` | SpiralIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); rate limited | busy / message / draw-first hint | browser | yes |
| /patient/[id]/tests | Tremor or walking | POST `/patients/{patient_id}/signals/{kind}` | MotionIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); rate limited | recording / message / - | backend tests only (needs a sensor) | no |
| /patient/[id]/tests | Voice | POST `/patients/{patient_id}/voice` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS); rate limited | recording / message / - | backend tests only (needs a microphone) | no |
| /patient/[id]/profile | List caregivers | GET `/patients/{patient_id}/caregivers` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / warns someone may still have access / empty text | browser | yes |
| /patient/[id]/profile | Invite | POST `/patients/{patient_id}/caregivers` | InviteIn | untyped | Bearer token | patient only for changes (route + RLS) | - / message / - | browser | yes |
| /patient/[id]/profile | Change access level | PATCH `/patients/{patient_id}/caregivers/{link_id}` | LinkPatch | untyped | Bearer token | patient only for changes (route + RLS) | - / message / - | backend tests only | no |
| /patient/[id]/profile | Remove access | DELETE `/patients/{patient_id}/caregivers/{link_id}` | - | untyped | Bearer token | patient only for changes (route + RLS) | - / message / - | browser | yes |
| /patient/[id]/profile | List contacts | GET `/patients/{patient_id}/emergency-contacts` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / error notice / - | browser | yes |
| /patient/[id]/profile | Add contact | POST `/patients/{patient_id}/emergency-contacts` | ContactIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / message / - | browser | yes |
| /patient/[id]/profile | Delete contact | DELETE `/patients/{patient_id}/emergency-contacts/{contact_id}` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - / message / - | browser | yes |
| /caregiver | Accept invitation | POST `/caregiver/accept` | AcceptIn | untyped | Bearer token | signed-in user with a code | - / message / - | browser | yes |
| /caregiver | My links | GET `/caregiver/links` | - | untyped | Bearer token | own links | - / message / empty text | browser | yes |
| /caregiver | Shared data | GET `/caregiver/patients/{patient_id}` | - | untyped | Bearer token | limited by the permission level (database function) | - / message / - | browser (fake database function) | yes |
| /caregiver | Notification choice | PATCH `/caregiver/links/{link_id}` | NotifyIn | untyped | Bearer token | own link | - / message / - | backend tests only | no |
| /caregiver | Leave | DELETE `/caregiver/links/{link_id}` | - | untyped | Bearer token | own link | - / message / - | backend tests only | no |
| /cohort | Patient groups | GET `/cohort/clusters` | - | untyped | Bearer token | clinician only (checked in the route) | loading / message / 'Not grouped' | browser | yes |
| /patient/[id]/evidence | Search | POST `/knowledge/search` | KnowledgeSearchIn | untyped | no | NO SIGN-IN CHECK on the server (public knowledge base) | busy / message / - | browser | yes |
| /patients | Condition list | GET `/knowledge/diseases` | - | untyped | no | NO SIGN-IN CHECK on the server | - / 'list unavailable' / - | browser | yes |
| /patient/[id]/analysis/[diseaseId] | Disease detail | GET `/knowledge/diseases/{disease_id}` | - | untyped | no | NO SIGN-IN CHECK on the server | loading / message / - | browser | yes |
| not called by a screen | - | GET `/patients/{patient_id}/risk` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - | backend tests | no |
| not called by a screen | - | GET `/patients/{patient_id}/explanations` | - | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - | backend tests | no |
| not called by a screen | - | POST `/patients/{patient_id}/observations` | ObservationBatchIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | - | backend tests | no |
| not called by a screen | - | GET `/agents/status` | - | untyped | no | NO SIGN-IN CHECK on the server | - | - | no |
| /models | Model registry | GET `/model-registry` | - | untyped | Bearer token | signed-in user | loading / message / empty text | browser | yes |
| /models | Model health | GET `/model-health` | - | untyped | Bearer token | signed-in user | loading / message / - | browser | yes |
| /models | Synthetic sandbox | POST `/research-sandbox/{task}` | SandboxIn | untyped | Bearer token | signed-in user; off unless enabled | busy / message / - | vitest, browser | yes |
| /models | Run research model | POST `/patients/{patient_id}/research-models/{modality}` | ResearchInputIn | untyped | Bearer token | any signed-in user; rows limited by database rules (RLS) | busy / message / - | backend tests only | no |
| /patient/[id]/analysis, longitudinal | Research signal | GET `/patients/{patient_id}/research-signal` | - | untyped | Bearer token | clinician only (checked in the route); off unless enabled | - / message / hidden | vitest, browser | yes |
| /ml-lab | Model info | GET `/demo/parkinsons-classifier/info` | - | untyped | Bearer token | signed-in user | loading / message / - | vitest, smoke | yes |
| /ml-lab | Run voice demo | POST `/demo/parkinsons-classifier` | ParkinsonsVoiceFeaturesIn | ParkinsonsPredictionOut | Bearer token | signed-in user | busy / message / abstention | vitest, smoke (mocked) | no |
| /ml-lab | Model info | GET `/demo/parkinsons-risk-classifier/info` | - | untyped | Bearer token | signed-in user | loading / message / - | vitest, smoke | yes |
| /ml-lab | Run risk demo | POST `/demo/parkinsons-risk-classifier` | ParkinsonsRiskFeaturesIn | ParkinsonsRiskPredictionOut | Bearer token | signed-in user | busy / message / abstention | vitest, smoke (mocked) | no |
