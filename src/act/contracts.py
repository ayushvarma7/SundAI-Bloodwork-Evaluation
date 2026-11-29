"""Part 2 data contracts (designdoc2 section 5). Every model has schema_version.

Additions to the doc's sketches (ADR P2-004): Snapshot.fact_alias (short f<n> ids shown to the LLM),
Snapshot.concepts (frozen concept metadata for the slice), Snapshot.focus, Snapshot.last_run_at.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


class _M(BaseModel):
    schema_version: int = SCHEMA_VERSION


# ----------------------------------------------------------------------------- 5.2 rules wrapper


class VariableValue(_M):
    name: str
    value: float | bool | None
    unit: str | None = None
    fact_ids: list[str] = Field(default_factory=list)
    observed_at: datetime | None = None
    draw_id: str | None = None
    derived: bool = False
    sensitive: bool = False
    status: str | None = None          # needs_signoff until the rules team confirms


class FiredRule(_M):
    rule: dict                          # RuleDef, verbatim
    snapshot_id: str
    evaluated_at: datetime
    inputs: dict[str, VariableValue]    # only variables referenced by trigger_expr
    urgent: bool
    unmapped_variables: list[str] = Field(default_factory=list)


class RulesResult(_M):
    fired: list[FiredRule] = Field(default_factory=list)
    evaluated_rule_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- 5.3 snapshot


class Snapshot(_M):
    snapshot_id: str
    parent_snapshot_id: str | None = None
    person_id: str
    known_at: datetime
    valid_at: datetime
    slice: dict
    gaps: list[dict] = Field(default_factory=list)
    cards: list[str] = Field(default_factory=list)
    card_payloads: dict[str, dict] = Field(default_factory=dict)
    variables: dict[str, VariableValue] = Field(default_factory=dict)   # rules track only
    config_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime
    # additions (ADR P2-004)
    fact_alias: dict[str, str] = Field(default_factory=dict)            # "f12" -> Part 1 fact_id
    concepts: dict[str, dict] = Field(default_factory=dict)             # concept_id -> name, kind, codes, unit
    focus: str | None = None
    last_run_at: datetime | None = None

    def facts(self) -> list[dict]:
        return [v["fact"] for v in self.slice.get("facts", [])]

    def alias_of(self) -> dict[str, str]:
        return {fid: a for a, fid in self.fact_alias.items()}

    def llm_view(self) -> "SnapshotLLMView":
        """The only view of a snapshot that prompt builders receive (section 9.1): no variables, no rules."""
        return SnapshotLLMView(
            snapshot_id=self.snapshot_id, person_id=self.person_id, valid_at=self.valid_at, known_at=self.known_at,
            facts=tuple(self.facts()), fact_alias=dict(self.fact_alias), concepts=dict(self.concepts),
            gaps=tuple(self.gaps), cards=tuple(self.cards), card_payloads=dict(self.card_payloads),
            focus=self.focus, last_run_at=self.last_run_at,
        )


@dataclass(frozen=True)
class SnapshotLLMView:
    """Frozen, rules-free view (no `variables` field, no fired rules). Prompt builders can't render what they
    can't access."""

    snapshot_id: str
    person_id: str
    valid_at: datetime
    known_at: datetime
    facts: tuple
    fact_alias: dict
    concepts: dict
    gaps: tuple
    cards: tuple
    card_payloads: dict
    focus: str | None = None
    last_run_at: datetime | None = None
    extras: dict = field(default_factory=dict)  # triage outputs (baseline flags, rare matches, mode, depth)

    def alias_of(self) -> dict[str, str]:
        return {fid: a for a, fid in self.fact_alias.items()}


# ----------------------------------------------------------------------------- 5.5 persona


class DoctorPersona(_M):
    doctor_id: str
    display_name: str
    version: int
    model_tier: str
    stance: str
    lens: list[str]
    caps: dict[str, int]
    modes: list[str]

    @property
    def ref(self) -> str:
        return f"{self.doctor_id}@{self.version}"


# ----------------------------------------------------------------------------- 5.9 digest and panel plan


class DigestItem(_M):
    key: str
    kind: Literal["action", "hypothesis"]
    support: int
    of: int
    cant_miss: bool = False
    variants: list[dict] = Field(default_factory=list)
    disputed: bool = False
    draft_refs: list[list[str]] = Field(default_factory=list)   # (doctor_id, aid/hid); internal only
    items: list[dict] = Field(default_factory=list)             # the proposing drafts' items (internal)


class PanelPlan(_M):
    run_id: str
    pass_no: int
    hypotheses: list[dict] = Field(default_factory=list)
    items: list[dict] = Field(default_factory=list)
    wellness: dict | None = None
    test_ranking: list[dict] = Field(default_factory=list)
    needs: list[dict] = Field(default_factory=list)
    blind_spots: list[str] = Field(default_factory=list)
    resolution_notes: list[dict] = Field(default_factory=list)
    verification: dict = Field(default_factory=dict)            # violations, unverified items, critic result
    seats: dict[str, str] = Field(default_factory=dict)         # doctor_id -> status (ok, abstained, low_trust)


# ----------------------------------------------------------------------------- 5.10 consolidated plan


class PlanEntry(_M):
    entry_id: str
    label: Literal["guideline+panel", "guideline", "panel", "tracks_disagree"]
    rule_items: list[FiredRule] = Field(default_factory=list)
    panel_items: list[dict] = Field(default_factory=list)
    conflicts: list[dict] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    display_priority: str = "routine"
    frozen: bool = False                                        # frozen as tracks_disagree by the loop


class ConsolidatedPlan(_M):
    run_id: str
    pass_no: int
    entries: list[PlanEntry] = Field(default_factory=list)
    hypotheses: list[dict] = Field(default_factory=list)
    wellness: dict | None = None
    urgent_alerts: list[str] = Field(default_factory=list)
    trail: list[dict] = Field(default_factory=list)


# ----------------------------------------------------------------------------- 5.12 run record


class RunRecord(_M):
    run_id: str
    person_id: str
    trigger: dict
    snapshots: list[str] = Field(default_factory=list)
    mode: str = ""
    depth: str = ""
    seats: dict[int, str] = Field(default_factory=dict)
    calls: list[dict] = Field(default_factory=list)
    budget: dict = Field(default_factory=dict)
    pass0: dict = Field(default_factory=dict)
    passes: list[dict] = Field(default_factory=list)
    final_plan_id: str | None = None
    review: dict | None = None
    status: Literal["running", "awaiting_review", "delivered", "degraded", "failed"] = "running"
    degraded_reasons: list[str] = Field(default_factory=list)
    started_at: datetime | None = None


# ----------------------------------------------------------------------------- 5.13 review


class ItemDecision(_M):
    entry_id: str
    decision: Literal["accept", "edit", "reject", "defer"]
    edits: dict | None = None
    reason: str | None = None


class HypothesisDecision(_M):
    hid: str
    decision: Literal["confirm", "rule_out", "keep_open"]
    reason: str | None = None
    reopen_after_days: int | None = None


class ReviewDecision(_M):
    run_id: str
    reviewer_id: str
    items: list[ItemDecision] = Field(default_factory=list)
    hypotheses: list[HypothesisDecision] = Field(default_factory=list)
    fact_corrections: list[dict] = Field(default_factory=list)
    added_facts: list[dict] = Field(default_factory=list)
    field_requests: list[dict] = Field(default_factory=list)
    rule_flags: list[dict] = Field(default_factory=list)
    card_feedback: list[dict] = Field(default_factory=list)
    added_actions: list[dict] = Field(default_factory=list)    # clinician-added actions (FB7)
    release_to_person: bool = False
    decided_at: datetime

    def check(self) -> list[str]:
        errs = [f"reject of {d.entry_id} needs a reason" for d in self.items
                if d.decision == "reject" and not (d.reason or "").strip()]
        return errs


Json = dict[str, Any]
