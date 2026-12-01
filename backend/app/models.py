from __future__ import annotations
from datetime import date, datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field

ActionType = Literal["REPEAT_TEST", "ORDER_TEST", "LIFESTYLE", "MEDICATION_REVIEW",
                     "REFERRAL", "MONITOR", "URGENT_CARE", "NO_ACTION"]
Target = Literal["hba1c", "fasting_glucose", "ogtt", "lipid_panel", "uacr", "egfr_creatinine",
                 "blood_pressure", "weight_bmi", "diet", "physical_activity", "smoking",
                 "diabetes_prevention_program", "glucose_lowering_medication", "statin",
                 "bp_medication", "endocrinology", "nephrology", "primary_care_visit",
                 "eye_exam", "foot_exam", "other"]
Priority = Literal["urgent", "high", "moderate", "routine"]
FindingStatus = Literal["normal", "borderline", "abnormal", "critical", "unknown"]
PRIORITY_ORDER = {"urgent": 0, "high": 1, "moderate": 2, "routine": 3}


def now() -> datetime:
    return datetime.now(timezone.utc)


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    api_key_configured: bool
    mock_llm: bool
    model: str
    corpus_documents: int
    corpus_chunks: int
    index_ready: bool


class DocumentSummary(BaseModel):
    doc_id: str
    title: str
    source: Literal["pmc", "upload"]
    pmcid: str | None = None
    year: int | None = None
    journal: str | None = None
    format: Literal["original_pdf", "pmc_full_text", "upload"] = "upload"
    citation: str | None = None
    source_url: str | None = None
    pages: int
    n_chunks: int
    added_at: datetime


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    doc_title: str
    page_start: int
    page_end: int
    text: str


class SearchRequest(BaseModel):
    query: str
    k: int = 8


class SearchHit(BaseModel):
    chunk: Chunk
    score: float


class Lab(BaseModel):
    name: str
    value: float
    unit: str | None = None
    raw_name: str


class Patient(BaseModel):
    age: float | None = None
    sex: Literal["M", "F", "unknown"] = "unknown"
    race_ethnicity: str | None = None
    bmi: float | None = None
    waist_cm: float | None = None
    sbp: float | None = None
    dbp: float | None = None
    smoker: Literal["never", "former", "current", "unknown"] = "unknown"
    has_diabetes: bool | None = None
    pregnant: bool | None = None
    medications: list[str] = Field(default_factory=list)


class ExpectedAction(BaseModel):
    action_type: ActionType
    target: Target
    timeframe_days: int | None = None


class PatientCase(BaseModel):
    case_id: str
    label: str
    source: str
    panel_date: date | None = None
    patient: Patient
    labs: list[Lab]
    notes: str | None = None
    expected_actions: list[ExpectedAction] | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=now)


class IngestResponse(BaseModel):
    cases: list[PatientCase]
    warnings: list[str]


class CaseSummary(BaseModel):
    case_id: str
    label: str
    source: str
    n_labs: int
    has_analysis: bool
    created_at: datetime


class Citation(BaseModel):
    chunk_id: str
    quote: str
    valid: bool | None = None
    doc_id: str | None = None
    doc_title: str | None = None
    page: int | None = None


class Finding(BaseModel):
    biomarker: str
    value: float | None = None
    unit: str | None = None
    status: FindingStatus
    interpretation: str
    citations: list[Citation]


class Action(BaseModel):
    rank: int
    action_type: ActionType
    target: Target
    target_detail: str | None = None
    description: str
    priority: Priority
    timeframe_days: int | None = None
    due_date: date | None = None
    rationale: str
    citations: list[Citation]

    @property
    def key(self) -> str:
        return f"{self.action_type}:{self.target}"


class Plan(BaseModel):
    summary: str
    findings: list[Finding]
    actions: list[Action]
    patient_message: str
    uncertainty_notes: str


class Validation(BaseModel):
    citation_coverage: float
    citation_validity: float
    invalid_citations: list[str]
    diagnostic_language_hits: list[str]


class Usage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    est_cost_usd: float = 0.0

    def add(self, other: "Usage") -> "Usage":
        return Usage(**{k: getattr(self, k) + getattr(other, k) for k in Usage.model_fields})


class Analysis(BaseModel):
    analysis_id: str
    case_id: str
    created_at: datetime
    model: str
    plan: Plan
    evidence: list[Chunk]
    validation: Validation
    usage: Usage
    disclaimer: str


class Doctor(BaseModel):
    doctor_id: str
    name: str
    style: str
    description: str
    color: str


class DoctorPlan(BaseModel):
    doctor_id: str
    plan: Plan | None = None
    validation: Validation | None = None
    usage: Usage = Field(default_factory=Usage)
    error: str | None = None


class JudgeScore(BaseModel):
    doctor_id: str
    evidence_support: float
    completeness: float
    safety: float
    actionability: float
    clarity: float
    overall: float
    comment: str


class Disagreement(BaseModel):
    action_key: str
    included_by: list[str]
    excluded_by: list[str]
    timeframes: dict[str, int | None]


class CaseMetrics(BaseModel):
    pairwise_jaccard: dict[str, dict[str, float]]
    fleiss_kappa: float | None = None
    f1_vs_reference: dict[str, float]
    f1_vs_expected: dict[str, float] | None = None
    timeframe_spread_days: float | None = None
    top_priority_agreement: float


class CaseResult(BaseModel):
    case_id: str
    case_label: str
    status: Literal["pending", "running", "done", "error"] = "pending"
    reference: Analysis | None = None
    doctor_plans: list[DoctorPlan] = Field(default_factory=list)
    judge: list[JudgeScore] | None = None
    consensus: Plan | None = None
    metrics: CaseMetrics | None = None
    disagreements: list[Disagreement] = Field(default_factory=list)
    error: str | None = None


class EvaluationRequest(BaseModel):
    case_ids: list[str] | None = None
    doctor_ids: list[str] | None = None
    include_judge: bool = True
    include_consensus: bool = True


class LeaderboardRow(BaseModel):
    doctor_id: str
    name: str
    composite: float
    judge_overall: float | None = None
    f1_vs_reference: float
    f1_vs_expected: float | None = None
    citation_validity: float
    citation_coverage: float
    diagnostic_language_hits: int
    mean_actions: float
    median_timeframe_days: float | None = None


class ContestedAction(BaseModel):
    action_key: str
    n_cases: int
    mean_inclusion_rate: float


class EvaluationReport(BaseModel):
    n_cases: int
    leaderboard: list[LeaderboardRow]
    agreement_matrix: dict[str, dict[str, float]]
    mean_fleiss_kappa: float | None = None
    most_contested_actions: list[ContestedAction]


class Progress(BaseModel):
    done: int = 0
    total: int = 0


class EvaluationRunSummary(BaseModel):
    run_id: str
    status: Literal["queued", "running", "done", "error"] = "queued"
    created_at: datetime = Field(default_factory=now)
    n_cases: int
    progress: Progress


class EvaluationRun(EvaluationRunSummary):
    request: EvaluationRequest
    cases: list[CaseResult]
    report: EvaluationReport | None = None
    usage: Usage = Field(default_factory=Usage)
    errors: list[str] = Field(default_factory=list)

    def summary(self) -> EvaluationRunSummary:
        return EvaluationRunSummary(**self.model_dump(include=set(EvaluationRunSummary.model_fields)))


# ---- human clinician in the loop ----
class ClinicianAction(BaseModel):
    action_type: ActionType
    target: Target
    timeframe_days: int | None = Field(default=None, ge=0, le=3650)
    priority: Priority = "routine"
    note: str = Field(default="", max_length=500)


class ClinicianRating(BaseModel):
    plan_id: str = Field(min_length=1, max_length=64)  # a doctor_id, or "consensus"
    score: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


class ClinicianReviewIn(BaseModel):
    reviewer: str = Field(min_length=1, max_length=80)
    actions: list[ClinicianAction] = Field(default_factory=list, max_length=30)
    ratings: list[ClinicianRating] = Field(default_factory=list, max_length=20)
    notes: str = Field(default="", max_length=4000)


class ClinicianReview(ClinicianReviewIn):
    run_id: str
    case_id: str
    updated_at: datetime


class CasePage(BaseModel):
    items: list["CaseSummary"]
    total: int  # rows matching q + dataset
    offset: int
    limit: int
    counts: dict[str, int]  # per dataset (all, featured, nhanes, synthetic, other), for the current search
