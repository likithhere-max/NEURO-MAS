# API integration matrix (13 December 2026)

69 client methods: 63 used by screens, 6 kept but not used by any screen. None is required-but-missing. Built by script from the route table, `frontend/lib/api.ts`, the screens and the access log of the browser run against the local database (real PostgreSQL + PostgREST, stand-in sign-in, no Gemini).

Columns: **DB tables** come from reading the code (approximate). **Screen states** means the consuming screen contains error and loading handling; it is a source check, not a per-call browser test. **Browser** is the best status seen for that call.

| Client method | Endpoint | Request → response | Authentication | Authorisation | DB tables | Use | Screen states | Browser |
|---|---|---|---|---|---|---|---|---|
| `getClusters` | GET `/cohort/clusters` | - → JSON (untyped) | Bearer | clinician check + RLS | conditions, medications, metric_readings, patients, profiles | used by screens: app/cohort | error yes, loading yes | 2xx |
| `streamSymptomAssessment` | POST `/workflows/symptom-assessment/{patient_id}/stream` | SymptomAssessmentIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token; also secret-key client | actions, agent_event_log, alerts, allergies, audit_events, caregiver_links, conditions, longitudinal_metrics, medications, metric_readings, observations, patients, symptom_assessments, workflows | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `register` | POST `/auth/signup` | UserCreate → JSON (untyped) | none (public), rate limited | invite code needed for the clinician role | profiles | used by screens: app/login | error yes, loading yes | 2xx |
| `forgotPassword` | POST `/auth/forgot-password` | ForgotPasswordIn → JSON (untyped) | none (public), rate limited | - | - | used by screens: app/forgot-password | error yes, loading yes | 2xx |
| `changePassword` | POST `/auth/change-password` | ChangePasswordIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | - | used by screens: app/account | error yes, loading yes | 2xx |
| `resetPassword` | POST `/auth/reset-password` | NewPasswordIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | - | used by screens: app/reset-password | error yes, loading yes | 2xx |
| `getModelHealth` | GET `/model-health` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/models | error yes, loading yes | 2xx |
| `getModelRegistry` | GET `/model-registry` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/models | error yes, loading yes | 2xx |
| `getResearchSignal` | GET `/patients/{patient_id}/research-signal` | - → JSON (untyped) | Bearer | clinician check + RLS | agent_event_log, allergies, conditions, longitudinal_metrics, medications, metric_readings, patients, profiles, symptom_assessments, workflows | used by screens: components/ResearchPanel | error yes, loading check | 2xx |
| `runSandbox` | POST `/research-sandbox/{task}` | SandboxIn → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/models | error yes, loading yes | 2xx |
| `runResearchModel` | POST `/patients/{patient_id}/research-models/{modality}` | ResearchInputIn → JSON (untyped) | Bearer | RLS by caller's token | metric_readings, observations, patients | used by screens: app/models | error yes, loading yes | no |
| `login` | POST `/auth/login` | LoginRequest → Token | none (public), rate limited | - | profiles | used by screens: app/login | error yes, loading yes | 2xx |
| `listPatients` | GET `/patients` | - → JSON (untyped) | Bearer | RLS by caller's token | conditions, patients | used by screens: app, app/patients, app/notifications, app/models, components/AppShell | error yes, loading yes | 2xx |
| `listAlerts` | GET `/alerts` | - → JSON (untyped) | Bearer | RLS by caller's token | alerts | used by screens: app, app/notifications, components/AppShell | error yes, loading yes | 2xx |
| `analyzeMotion` | POST `/patients/{patient_id}/signals/{kind}` | MotionIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | metric_readings, patients | used by screens: app/patient/[id]/tests | error yes, loading yes | 2xx |
| `analyzeSpiral` | POST `/patients/{patient_id}/spiral` | SpiralIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | metric_readings, patients | used by screens: app/patient/[id]/tests | error yes, loading yes | 2xx |
| `analyzeVoice` | POST `/patients/{patient_id}/voice` | - → JSON (untyped) | Bearer, rate limited | RLS by caller's token | metric_readings, patients | used by screens: app/patient/[id]/tests | error yes, loading yes | 2xx |
| `getMonitoring` | GET `/patients/{patient_id}/monitoring` | - → JSON (untyped) | Bearer | RLS by caller's token | metric_readings, patients | used by screens: app, components/MonitoringPanel | error yes, loading yes | 2xx |
| `getMedicationResponse` | GET `/patients/{patient_id}/medication-response` | - → JSON (untyped) | Bearer | RLS by caller's token | metric_readings, patients | used by screens: components/MonitoringPanel | error yes, loading yes | 2xx |
| `extractReport` | POST `/patients/{patient_id}/reports/extract` | - → JSON (untyped) | Bearer, rate limited | RLS by caller's token | metric_readings, observations, patients | used by screens: app/patient/[id]/reports | error yes, loading yes | 2xx |
| `saveReport` | POST `/patients/{patient_id}/reports` | ReportSaveIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | allergies, conditions, medications, metric_readings, observations, patients | used by screens: app/patient/[id]/reports | error yes, loading yes | 2xx |
| `listReports` | GET `/patients/{patient_id}/reports` | - → JSON (untyped) | Bearer | RLS by caller's token | observations, patients | used by screens: app, app/patient/[id]/reports | error yes, loading yes | 2xx |
| `getPatient` | GET `/patients/{patient_id}` | - → PatientOut | Bearer | RLS by caller's token | conditions, patients | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `createPatient` | POST `/patients` | PatientCreate → PatientOut | Bearer | RLS by caller's token; also secret-key client | patients, profiles | used by screens: app/patients | error yes, loading yes | 2xx |
| `addObservations` | POST `/patients/{patient_id}/observations` | ObservationBatchIn → JSON (untyped) | Bearer | RLS by caller's token | observations, patients | kept, no screen uses it | - | no |
| `listCaregivers` | GET `/patients/{patient_id}/caregivers` | - → JSON (untyped) | Bearer | RLS by caller's token | caregiver_links, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `inviteCaregiver` | POST `/patients/{patient_id}/caregivers` | InviteIn → JSON (untyped) | Bearer | RLS by caller's token | caregiver_links, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `updateCaregiver` | PATCH `/patients/{patient_id}/caregivers/{link_id}` | LinkPatch → JSON (untyped) | Bearer | RLS by caller's token | caregiver_links, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `revokeCaregiver` | DELETE `/patients/{patient_id}/caregivers/{link_id}` | - → JSON (untyped) | Bearer | RLS by caller's token | caregiver_links, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `listEmergencyContacts` | GET `/patients/{patient_id}/emergency-contacts` | - → JSON (untyped) | Bearer | RLS by caller's token | emergency_contacts, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `addEmergencyContact` | POST `/patients/{patient_id}/emergency-contacts` | ContactIn → JSON (untyped) | Bearer | RLS by caller's token | emergency_contacts, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `deleteEmergencyContact` | DELETE `/patients/{patient_id}/emergency-contacts/{contact_id}` | - → JSON (untyped) | Bearer | RLS by caller's token | emergency_contacts, patients | used by screens: components/CaregiverManager | error yes, loading check | 2xx |
| `acceptCaregiverCode` | POST `/caregiver/accept` | AcceptIn → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/caregiver | error yes, loading check | 2xx |
| `myCaregiverLinks` | GET `/caregiver/links` | - → JSON (untyped) | Bearer | RLS by caller's token | caregiver_links | used by screens: app/caregiver | error yes, loading check | 2xx |
| `setCaregiverNotify` | PATCH `/caregiver/links/{link_id}` | NotifyIn → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/caregiver | error yes, loading check | 2xx |
| `leaveCaregiverLink` | DELETE `/caregiver/links/{link_id}` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/caregiver | error yes, loading check | 2xx |
| `caregiverView` | GET `/caregiver/patients/{patient_id}` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/caregiver | error yes, loading check | 2xx |
| `listMedications` | GET `/patients/{patient_id}/medications` | - → JSON (untyped) | Bearer | RLS by caller's token | medications, patients | used by screens: components/MedicationHistory | error yes, loading yes | 2xx |
| `changeMedication` | PATCH `/patients/{patient_id}/medications/{medication_id}` | MedicationChangeIn → JSON (untyped) | Bearer | RLS by caller's token | medications | used by screens: components/MedicationHistory | error yes, loading yes | 2xx |
| `addMedication` | POST `/patients/{patient_id}/medications` | MedicationIn → JSON (untyped) | Bearer | RLS by caller's token | medications, patients | used by screens: components/MedicationHistory | error yes, loading yes | 2xx |
| `getTimeline` | GET `/patients/{patient_id}/timeline` | - → JSON (untyped) | Bearer | RLS by caller's token | audit_events | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `getRisk` | GET `/patients/{patient_id}/risk` | - → JSON (untyped) | Bearer | RLS by caller's token | agent_event_log | kept, no screen uses it | - | no |
| `getPatientAlerts` | GET `/patients/{patient_id}/alerts` | - → JSON (untyped) | Bearer | RLS by caller's token | alerts | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `getExplanations` | GET `/patients/{patient_id}/explanations` | - → JSON (untyped) | Bearer | RLS by caller's token | actions, agent_event_log, workflows | kept, no screen uses it | - | no |
| `triggerWorkflow` | POST `/workflows/neurological-assessment/{patient_id}` | WorkflowTriggerIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token; also secret-key client | actions, agent_event_log, alerts, allergies, audit_events, caregiver_links, conditions, longitudinal_metrics, medications, metric_readings, observations, patients, workflows | kept, no screen uses it | - | no |
| `getWorkflow` | GET `/workflows/{workflow_id}` | - → JSON (untyped) | Bearer | RLS by caller's token | actions, agent_event_log, audit_events, workflows | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `searchKnowledge` | POST `/knowledge/search` | KnowledgeSearchIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | - | used by screens: app/patient/[id]/evidence | error yes, loading check | 2xx |
| `listDiseases` | GET `/knowledge/diseases` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/patients | error yes, loading yes | 2xx |
| `getDisease` | GET `/knowledge/diseases/{disease_id}` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/patient/[id]/analysis/[diseaseId] | error yes, loading yes | 2xx |
| `acknowledgeAlert` | POST `/alerts/{alert_id}/acknowledge` | AlertAcknowledgeIn → JSON (untyped) | Bearer | clinician check + RLS | alerts, audit_events, profiles | used by screens: app/notifications, components/AlertCenter | error yes, loading check | 2xx |
| `approveAction` | POST `/alerts/actions/{action_id}/approve` | - → JSON (untyped) | Bearer | clinician check + RLS | actions, audit_events, profiles | used by screens: components/PendingApprovals, components/ActionsPanel | error yes, loading check | 2xx |
| `listPendingActions` | GET `/alerts/actions/pending` | - → JSON (untyped) | Bearer | clinician check + RLS | actions, patients, profiles, workflows | used by screens: components/PendingApprovals | error yes, loading yes | 2xx |
| `listAllergies` | GET `/patients/{patient_id}/allergies` | - → JSON (untyped) | Bearer | RLS by caller's token | allergies, patients | used by screens: components/AllergyList | error yes, loading yes | 2xx |
| `addAllergy` | POST `/patients/{patient_id}/allergies` | AllergyIn → JSON (untyped) | Bearer | RLS by caller's token | allergies, patients | used by screens: components/AllergyList | error yes, loading yes | 2xx |
| `getAiConsent` | GET `/patients/{patient_id}/ai-consent` | - → JSON (untyped) | Bearer | RLS by caller's token | patients | used by screens: components/PrivacyControls | error yes, loading yes | 2xx |
| `setAiConsent` | PUT `/patients/{patient_id}/ai-consent` | AIConsentIn → JSON (untyped) | Bearer | RLS by caller's token | audit_events, patients | used by screens: components/PrivacyControls | error yes, loading yes | 2xx |
| `exportRecord` | GET `/patients/{patient_id}/export` | - → JSON (untyped) | Bearer, rate limited | RLS by caller's token | audit_events, patients | used by screens: components/PrivacyControls | error yes, loading yes | 2xx |
| `agentsStatus` | GET `/agents/status` | - → JSON (untyped) | Bearer | RLS by caller's token | - | kept, no screen uses it | - | no |
| `addCondition` | POST `/patients/{patient_id}/conditions` | ConditionIn → JSON (untyped) | Bearer | RLS by caller's token | conditions, patients | used by screens: app/patients | error yes, loading yes | 2xx |
| `triggerSymptomAssessment` | POST `/workflows/symptom-assessment/{patient_id}` | SymptomAssessmentIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token; also secret-key client | actions, agent_event_log, alerts, allergies, audit_events, caregiver_links, conditions, longitudinal_metrics, medications, metric_readings, observations, patients, symptom_assessments, workflows | kept, no screen uses it | - | no |
| `getSymptomAssessmentHistory` | GET `/workflows/symptom-assessment/{patient_id}/history` | - → JSON (untyped) | Bearer | RLS by caller's token | symptom_assessments | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `getChatHistory` | GET `/patients/{patient_id}/chat/history` | - → JSON (untyped) | Bearer | RLS by caller's token | chat_messages, patients | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `sendChat` | POST `/patients/{patient_id}/chat` | ChatMessageIn → JSON (untyped) | Bearer, rate limited | RLS by caller's token | agent_event_log, chat_messages, conditions, patients, symptom_assessments, workflows | used by screens: components/PatientContext | error yes, loading yes | 2xx |
| `mlClassifierInfo` | GET `/demo/parkinsons-classifier/info` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/ml-lab | error yes, loading check | 2xx |
| `mlClassify` | POST `/demo/parkinsons-classifier` | ParkinsonsVoiceFeaturesIn → ParkinsonsPredictionOut | Bearer | RLS by caller's token | - | used by screens: app/ml-lab | error yes, loading check | 2xx |
| `mlRiskClassifierInfo` | GET `/demo/parkinsons-risk-classifier/info` | - → JSON (untyped) | Bearer | RLS by caller's token | - | used by screens: app/ml-lab | error yes, loading check | 2xx |
| `mlRiskClassify` | POST `/demo/parkinsons-risk-classifier` | ParkinsonsRiskFeaturesIn → ParkinsonsRiskPredictionOut | Bearer | RLS by caller's token | - | used by screens: app/ml-lab | error yes, loading check | 2xx |
| `addMetricReading` | POST `/patients/{patient_id}/metric-readings` | MetricReadingIn → JSON (untyped) | Bearer | RLS by caller's token | metric_readings, patients | used by screens: app/patient/[id]/longitudinal | error yes, loading check | 2xx |
| `addLongitudinalMetric` | POST `/patients/{patient_id}/longitudinal-metrics` | LongitudinalMetricIn → JSON (untyped) | Bearer | RLS by caller's token | longitudinal_metrics, patients | used by screens: app/patient/[id]/longitudinal | error yes, loading check | 2xx |

## Server routes with no client method

| Endpoint | Authentication |
|---|---|
| GET `/` | none |
| GET `/health` | none |
| GET `/model-monitoring` | Bearer |
| GET `/patients/{patient_id}/agent-events` | Bearer |
| GET `/research-models` | Bearer |
| GET `/version` | none |
| GET `/whoami` | Bearer |
