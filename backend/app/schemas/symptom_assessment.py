"""
Natural-language symptom assessment schemas (new feature, 2-day review sprint).

Purpose: let a patient describe symptoms in their own words instead of
picking from a fixed disease list or hand-building a structured payload.
This module defines ONLY the extraction contract -- it does not change any
existing agent. The extraction result is converted (see
app/services/symptom_extraction.py) into the same `SymptomIn` list every
downstream agent (data_intake, neuro_diagnostic, risk_stratification,
knowledge, personalization) already consumes, so the multi-agent pipeline
itself is completely unmodified by this feature.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field


class ExtractedSymptom(BaseModel):
    name: str
    location: Optional[str] = None
    onset: Optional[str] = None
    frequency: Optional[str] = None
    severity: Optional[str] = None  # "mild" | "moderate" | "severe" | None if not stated
    context: Optional[str] = None  # e.g. "primarily at rest", "worse in the evening"
    # 2026-12-22 audit F1: laterality, progression, status and the exact supporting words. Optional for compatibility
    # with stored rows; validated after extraction against the patient's text (see symptom_extraction.ground_profile).
    laterality: Optional[str] = None      # "left" | "right" | "bilateral" | None if not stated
    progression: Optional[str] = None     # "worsening" | "improving" | "stable" | None if not stated
    status: Optional[str] = None          # "present" (default) | "denied" | "past" | "hypothetical" | "uncertain"
    evidence_quote: Optional[str] = None  # the patient's exact words this symptom was read from
    evidence_in_text: Optional[bool] = None   # set by validation, never by the model
    origin: Optional[str] = None          # "reported" (patient's words) | "inferred" (interpretation) -- set by validation
    source: Optional[str] = None          # "extraction" | "built_in_reader" | "gap_recognition"


class ExtractedSymptomProfile(BaseModel):
    """Gemini's structured output for free-text -> structured clinical features.

    Every field is either lifted directly from the patient's own words or
    left empty/None -- the extraction prompt (see symptom_extraction.py)
    explicitly forbids inventing a symptom, duration, or severity the
    patient did not state. This schema has no diagnosis/condition/risk
    field on purpose: extraction never gets to guess a disease.
    """

    symptoms: list[ExtractedSymptom] = Field(default_factory=list)
    associated_features: list[str] = Field(default_factory=list)
    duration: Optional[str] = None
    progression: Optional[str] = None  # "progressive" | "stable" | "improving" | "unknown"
    triggers: list[str] = Field(default_factory=list)
    relieving_factors: list[str] = Field(default_factory=list)
    relevant_history: list[str] = Field(default_factory=list)
    medications_mentioned: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(
        default_factory=list,
        description="What the extractor flagged as ambiguous or not stated, e.g. "
        "'exact onset date not given'. Never left implicit -- always explicit.",
    )


class QuickCheck(BaseModel):
    """Optional yes/no answers about the four things the risk rules look for. Left out = not sure (never read as "no")."""
    worse: Optional[Literal["yes", "no"]] = None
    shaking: Optional[Literal["yes", "no"]] = None
    walking: Optional[Literal["yes", "no"]] = None
    fits: Optional[Literal["yes", "no"]] = None


class SymptomAssessmentIn(BaseModel):
    # Only what is reported NOW. Earlier reports are separate records; the server reads them itself.
    free_text: str = Field(max_length=20_000)
    quick_check: Optional[QuickCheck] = None
    # An earlier visit entered now, by a clinician. The time of saving is kept separately (created_at) and never changed.
    visit_date: Optional[date] = None
    record_origin: Optional[Literal["synthetic"]] = None      # invented history: stays with the record and is shown on it
    # Optional structured follow-up answers from the guided questions in the
    # UI (section 18 of the brief) -- merged into the extraction prompt as
    # additional, explicitly-labeled patient-provided context, never treated
    # as more authoritative than the free text.
    onset_answer: Optional[str] = Field(default=None, max_length=2_000)
    worsening_answer: Optional[str] = Field(default=None, max_length=2_000)
    severity_answer: Optional[str] = Field(default=None, max_length=2_000)
    frequency_answer: Optional[str] = Field(default=None, max_length=2_000)
    location_answer: Optional[str] = Field(default=None, max_length=2_000)
    triggers_answer: Optional[str] = Field(default=None, max_length=2_000)
    associated_symptoms_answer: Optional[str] = Field(default=None, max_length=2_000)


class SymptomAssessmentOut(BaseModel):
    id: str
    patient_id: str
    workflow_id: Optional[str] = None
    free_text: str
    extracted: ExtractedSymptomProfile
    created_at: str