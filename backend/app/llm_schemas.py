"""Pydantic models the LLM fills (smaller than the contract models)."""
from typing import Literal
from pydantic import BaseModel
from .models import ActionType, Target, Priority, FindingStatus


class LLMCitation(BaseModel):
    chunk_id: str
    quote: str


class LLMFinding(BaseModel):
    biomarker: str
    value: float | None
    unit: str | None
    status: FindingStatus
    interpretation: str
    citations: list[LLMCitation]


class LLMAction(BaseModel):
    action_type: ActionType
    target: Target
    target_detail: str | None
    description: str
    priority: Priority
    timeframe_days: int | None
    rationale: str
    citations: list[LLMCitation]


class LLMPlan(BaseModel):
    summary: str
    findings: list[LLMFinding]
    actions: list[LLMAction]
    patient_message: str
    uncertainty_notes: str


class LLMJudgeItem(BaseModel):
    plan_label: str
    evidence_support: int
    completeness: int
    safety: int
    actionability: int
    clarity: int
    overall: int
    comment: str


class LLMJudgeOutput(BaseModel):
    scores: list[LLMJudgeItem]


class MappedLab(BaseModel):
    name: str
    value: float
    unit: str | None
    raw_name: str


class MappedCase(BaseModel):
    age: float | None
    sex: Literal["M", "F", "unknown"]
    bmi: float | None
    sbp: float | None
    dbp: float | None
    smoker: Literal["never", "former", "current", "unknown"]
    has_diabetes: bool | None
    medications: list[str]
    labs: list[MappedLab]
    unmapped_keys: list[str]
