from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field


class Demographics(BaseModel):
    age: Optional[int] = None
    sex: Optional[str] = None


class DiseaseState(BaseModel):
    """D_t"""
    conditions: list[str] = Field(default_factory=list)
    subtypes: dict[str, str] = Field(default_factory=dict)
    stage: dict[str, str] = Field(default_factory=dict)


class SymptomState(BaseModel):
    """S_t"""
    active_symptoms: list[dict[str, Any]] = Field(default_factory=list)
    severity_scores: dict[str, float] = Field(default_factory=dict)


class MedicationState(BaseModel):
    """M_t"""
    active_medications: list[dict[str, Any]] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    adherence_pct_30d: Optional[float] = None


class RiskState(BaseModel):
    """R_t"""
    current_risk: dict[str, Any] = Field(default_factory=dict)


class BehavioralState(BaseModel):
    """B_t - lifestyle / behavior"""
    sleep_hours_avg_7d: Optional[float] = None
    activity_level: Optional[str] = None
    mood: Optional[str] = None


class CognitiveState(BaseModel):
    """C_t"""
    cognitive_scores: dict[str, float] = Field(default_factory=dict)
    mobility_notes: Optional[str] = None
    tremor_notes: Optional[str] = None


class AdherenceState(BaseModel):
    """A_t"""
    monitoring_adherence_pct: Optional[float] = None
    missed_checkins_7d: int = 0


class EnvironmentalState(BaseModel):
    """E_t - environmental / contextual"""
    caregiver_present: Optional[bool] = None
    context_notes: Optional[str] = None


class LongitudinalTrend(BaseModel):
    metric: str
    baseline_value: Optional[float] = None
    current_value: Optional[float] = None
    trend: str = "unknown"  # "improving" | "stable" | "deteriorating" | "unknown"
    delta: Optional[float] = None
    window: str = "unspecified"
    # Personalized within-patient anomaly detection (Roadmap item 6, Track 1):
    # real statistics (mean/stdev) over THIS patient's own historical
    # metric_readings -- never a population model. Computed in
    # repository.build_patient_state() via app/ml/personalized_anomaly.py.
    # Defaults reflect "not enough history yet", not "no anomaly found".
    anomaly_method: Optional[str] = None  # "z_score" | "zero_variance" | "insufficient_history" | None
    anomaly_z_score: Optional[float] = None
    is_personal_anomaly: bool = False
    readings_available: int = 0
    # Full structured longitudinal report (app/ml/longitudinal.AnomalyReport.as_dict()): method/version, baseline,
    # statistics, thresholds with provenance, signals, data-quality warnings, limitations. None when no readings.
    anomaly_report: Optional[dict] = None


class PatientPreferences(BaseModel):
    preferred_language: Optional[str] = None
    communication_channel: Optional[str] = None
    notification_opt_in: bool = True


class ClinicianConstraints(BaseModel):
    restricted_actions: list[str] = Field(default_factory=list)
    notes: Optional[str] = None


class PatientState(BaseModel):
    """The full longitudinal, personalized patient state ("the blackboard")."""

    patient_id: str
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    demographics: Demographics = Field(default_factory=Demographics)
    disease_state: DiseaseState = Field(default_factory=DiseaseState)
    symptom_state: SymptomState = Field(default_factory=SymptomState)
    medication_state: MedicationState = Field(default_factory=MedicationState)
    risk_state: RiskState = Field(default_factory=RiskState)
    behavioral_state: BehavioralState = Field(default_factory=BehavioralState)
    cognitive_state: CognitiveState = Field(default_factory=CognitiveState)
    adherence_state: AdherenceState = Field(default_factory=AdherenceState)
    environmental_state: EnvironmentalState = Field(default_factory=EnvironmentalState)

    comorbidities: list[str] = Field(default_factory=list)
    seizure_history: list[dict[str, Any]] = Field(default_factory=list)
    previous_neurological_events: list[dict[str, Any]] = Field(default_factory=list)
    longitudinal_trends: list[LongitudinalTrend] = Field(default_factory=list)
    wearable_metrics: dict[str, Any] = Field(default_factory=dict)

    # Raw readings per metric as (timestamps, values), for trained-model inputs. Never serialised.
    metric_series: dict[str, tuple[list, list]] = Field(default_factory=dict, exclude=True)

    patient_preferences: PatientPreferences = Field(default_factory=PatientPreferences)
    clinician_constraints: ClinicianConstraints = Field(default_factory=ClinicianConstraints)

    current_alerts: list[str] = Field(default_factory=list)
    active_workflows: list[str] = Field(default_factory=list)

    # Privacy controls (app/core/privacy.py). Consent defaults to FALSE: no recorded consent => no external LLM call.
    external_ai_consent: bool = False
    # Identifiers (e.g. the patient's name) masked from anything sent to an external model; never serialised.
    redaction_identifiers: list[str] = Field(default_factory=list, exclude=True)

    data_completeness: float = Field(
        default=0.0, ge=0.0, le=1.0,
        description="Fraction of expected state fields with real (non-null) data. "
                    "Used by agents/consensus to discount low-quality inputs.",
    )

    def compute_completeness(self) -> float:
        """Best-effort data-quality signal used to weight agent confidence.

        This is a simple heuristic (fraction of populated top-level
        sub-states), NOT a validated clinical data-quality metric.
        """
        checks = [
            bool(self.demographics.age),
            bool(self.disease_state.conditions),
            bool(self.symptom_state.active_symptoms),
            bool(self.medication_state.active_medications),
            self.medication_state.adherence_pct_30d is not None,
            bool(self.longitudinal_trends),
            bool(self.wearable_metrics),
            self.cognitive_state.cognitive_scores != {},
        ]
        return round(sum(1 for c in checks if c) / len(checks), 2)