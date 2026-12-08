"""Canonical data contracts (design doc section 5)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from accum import config


# ----------------------------------------------------------------------------- enums


class FactKind(str, Enum):
    STATE = "state"
    MEASUREMENT = "measurement"
    EVENT = "event"
    REPORTED = "reported"
    DEMOGRAPHIC = "demographic"
    GENOTYPE = "genotype"
    HYPOTHESIS = "hypothesis"
    PLAN = "plan"
    QUESTION = "question"
    IMPUTED = "imputed"
    # A licensed clinician's recorded decision (Part 2 change R1). Human, so evidence-eligible.
    CLINICIAN_ASSESSMENT = "clinician_assessment"


class TimePrecision(str, Enum):
    EXACT = "exact"
    DAY = "day"
    MONTH = "month"
    HALF_YEAR = "half_year"
    YEAR = "year"
    CYCLE = "cycle"
    APPROXIMATE = "approximate"


class LabelRole(str, Enum):
    INPUT = "input"
    REPORTED_ACTION = "reported_action"
    PRESCRIPTION = "prescription"
    CLINICIAN_ACTION = "clinician_action"
    DIAGNOSIS_ANSWER = "diagnosis_answer"
    SURVEY_META = "survey_meta"


#: Facts of these kinds are never evidence (principle P6).
INFERRED_KINDS = frozenset({FactKind.HYPOTHESIS, FactKind.PLAN, FactKind.QUESTION, FactKind.IMPUTED})
#: Kinds only the Part 2 reasoner may write.
REASONER_KINDS = frozenset({FactKind.HYPOTHESIS, FactKind.PLAN, FactKind.QUESTION})
#: Kinds whose valid interval is a true interval (closed on change). Everything else is a point,
#: and (valid_from, valid_to) is then the window in which the point happened.
INTERVAL_KINDS = frozenset({FactKind.STATE})
COARSE_PRECISIONS = frozenset(
    {TimePrecision.MONTH, TimePrecision.HALF_YEAR, TimePrecision.YEAR, TimePrecision.CYCLE, TimePrecision.APPROXIMATE}
)

Assertion = Literal["present", "absent", "possible", "unknown"]


def utc(dt: datetime | date | str | None) -> datetime | None:
    """Coerce to a timezone-aware UTC datetime. Naive values are taken to be UTC."""
    if dt is None:
        return None
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    if isinstance(dt, date) and not isinstance(dt, datetime):
        dt = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- documents


class RawDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_id: str
    patient_id: str
    doc_type: Literal[
        "lab_panel_row", "fhir_bundle", "clinic_note", "lab_report", "patient_answer", "device_export",
        "clinician_review", "clinician_note",  # Part 2 changes R1 / FB5
    ]
    authored_at: datetime | None
    authored_precision: TimePrecision
    received_at: datetime
    source: str
    synthetic: bool  # required, no default
    licence: str  # required
    reply_to: str | None = None
    content_path: str

    @field_validator("authored_at", "received_at", mode="before")
    @classmethod
    def _utc(cls, v):
        return utc(v)

    @field_validator("licence")
    @classmethod
    def _licence_nonempty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("licence must be a non-empty string")
        return v


# ----------------------------------------------------------------------------- facts


class Provenance(BaseModel):
    doc_id: str
    span: tuple[int, int] | None = None
    extractor: str
    run_id: str
    confidence: float | None = None
    cites: list[str] = Field(default_factory=list)

    @field_validator("span")
    @classmethod
    def _span_order(cls, v):
        if v is not None and (v[0] < 0 or v[1] < v[0]):
            raise ValueError(f"invalid span {v}")
        return v


class Fact(BaseModel):
    fact_id: str
    patient_id: str
    concept_id: str
    schema_version: int
    kind: FactKind
    subject: Literal["patient", "family_member"] = "patient"
    relation: str | None = None
    assertion: Assertion
    value: float | str | dict | None = None
    unit: str | None = None
    original_value: str | None = None
    original_unit: str | None = None
    reference_range: str | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    valid_precision: TimePrecision
    recorded_at: datetime
    superseded_at: datetime | None = None
    provenance: Provenance
    label_role: LabelRole
    flags: list[str] = Field(default_factory=list)
    # Not in the section 5.2 sketch but required by sections 5.5 and 6 ("keep ... as an attribute").
    attributes: dict[str, Any] = Field(default_factory=dict)
    # System-time version of this logical fact (ADR-005). Version 1 is the first belief.
    version: int = 1

    @field_validator("valid_from", "valid_to", "recorded_at", "superseded_at", mode="before")
    @classmethod
    def _utc(cls, v):
        return utc(v)

    @model_validator(mode="after")
    def _check(self) -> "Fact":
        # C1
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("valid_to < valid_from")
        if self.superseded_at and self.superseded_at < self.recorded_at:
            raise ValueError("superseded_at < recorded_at")
        # C2
        if (
            self.kind == FactKind.MEASUREMENT
            and isinstance(self.value, (int, float))
            and not isinstance(self.value, bool)
            and not self.unit
            and "unit_unnormalized" not in self.flags
        ):
            raise ValueError("numeric measurement requires a unit (or the unit_unnormalized flag)")
        # C3
        if self.kind in REASONER_KINDS:
            if self.provenance.extractor != "reasoner":
                raise ValueError(f"kind {self.kind.value} may only be written by the reasoner")
            if not self.provenance.cites:
                raise ValueError(f"kind {self.kind.value} requires non-empty provenance.cites")
        # C4
        if self.kind == FactKind.IMPUTED and not config.get("allow_imputed", False):
            raise ValueError("imputed facts are blocked (config.allow_imputed is false)")
        if self.subject == "family_member" and not self.relation:
            raise ValueError("family_member facts need a relation")
        if self.version < 1:
            raise ValueError("version must be >= 1")
        return self

    @property
    def is_inferred(self) -> bool:
        return self.kind in INFERRED_KINDS

    @property
    def item_key(self) -> str | None:
        """Identity of the thing inside a generic concept (e.g. the drug inside c.medication)."""
        if isinstance(self.value, dict) and self.value.get("name"):
            return str(self.value["name"]).strip().lower()
        return None

    def logical_key(self) -> tuple:
        return (self.patient_id, self.concept_id, self.subject, self.relation or "", self.item_key or "")


# ----------------------------------------------------------------------------- results


class FactView(BaseModel):
    """A fact as returned by a view, with view-time annotations."""

    fact: Fact
    time_uncertain: bool = False
    closed: bool = False
    retracted: bool = False


class IngestResult(BaseModel):
    doc_id: str
    duplicate: bool = False
    facts_written: list[str] = Field(default_factory=list)
    facts_closed: list[str] = Field(default_factory=list)
    facts_superseded: list[str] = Field(default_factory=list)
    withheld: int = 0
    proposals: list[dict] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
