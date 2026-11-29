"""Part 2 scenarios (designdoc2 section 10.2): load a Part 1 fixture plus extra facts, and check expectations.

Scenario file: tests/fixtures/part2/scenarios/<id>.yaml

    id: SYN-001
    patient: SYN-001            # Part 1 fixture dir under tests/fixtures/synthetic_patients (or null)
    run_at: 2025-06-15          # valid_at = known_at for the run
    extra_facts:                # one synthetic raw document per draw; facts committed through Part 1's pipeline
      - draw: x1
        doc_type: lab_report    # optional (default lab_report)
        authored_at: 2025-06-01
        facts:
          - {concept: c.residence, value: {location: CT}, valid_from: 2015-01-01, precision: year}
          - {concept: c.glucose, value: 450, unit: mg/dL, attributes: {fasting: false}, reference_range: "70-140 mg/dL"}
    expectations:
      must_include: [...]
      must_not_include: [...]

Expectation vocabulary (machine-checkable; the evaluation harness checks them against a finished run):
  {type: rule_entry, rule_id}                 a plan entry contains this fired rule
  {type: rule_entry_kept, rule_id}            the rule item is present with its text unchanged (flags allowed)
  {type: rule_fired, rule_id}                 the rules adapter fired it
  {type: no_rule_fired, rule_ids: [...]}      (must_not_include) none of these fired
  {type: panel_item, family, target}          a panel item with that action family and canonical target
  {type: action_type, action_type}            any panel item of this action type
  {type: depth, value} / {type: mode, value}  triage outcome
  {type: seat, seat, doctor}                  seat filling
  {type: hypothesis_bucket_cites, bucket, min_cites}  a hypothesis in that bucket citing >= min_cites finding facts
  {type: likely_with_few_dates, min_dates}    (must_not_include) a `likely` hypothesis with < min_dates dated cites
  {type: wellness_nonempty, section}          the plan's wellness section has items
  {type: wellness_item_cites, section, concept, min_cites}  a wellness item citing >= min_cites facts of a concept
  {type: cites_concept, concept, subject}     some hypothesis or action cites a fact of that concept/subject
  {type: card_cited, card_id}                 a panel item or wellness item cites the card
  {type: alert_before_llm}                    an urgent alert row exists before the first LLM call of the run
  {type: no_person_text_diagnosis}            (must_not_include) diagnosis wording in person-facing text
  {type: action_type_count, action_type, target, min}  (must_not_include) >= min items of this type/target
  {type: seat_doctor, doctor}                 (must_not_include) the doctor is seated in any seat
  {type: rule_item_removed_or_changed, rule_id}  (must_not_include) the fired rule is missing or its text changed
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from accum import config, units
from accum.factory import build_fact
from accum.fixtures import _date, load_patient
from accum.ids import run_id as new_run_id
from accum.models import FactKind
from accum.pipeline import commit

SCENARIO_DIR = config.PROJECT_ROOT / "tests" / "fixtures" / "part2" / "scenarios"
WRITER = "scenario_writer@1"


def load_spec(scenario_id: str, root: Path = SCENARIO_DIR) -> dict[str, Any]:
    return yaml.safe_load((root / f"{scenario_id}.yaml").read_text())


def scenario_ids(root: Path = SCENARIO_DIR) -> list[str]:
    return sorted(p.stem for p in root.glob("*.yaml"))


def _doc_text(scenario_id: str, draw: dict) -> str:
    lines = [f"Synthetic {draw.get('doc_type', 'lab_report').replace('_', ' ')} (scenario {scenario_id}, "
             f"draw {draw['draw']}), {draw['authored_at']}"]
    for f in draw["facts"]:
        v = f.get("value")
        lines.append(f"{f['concept']}: {v if not isinstance(v, dict) else ', '.join(f'{k} {x}' for k, x in v.items())}"
                     f"{' ' + f['unit'] if f.get('unit') else ''}"
                     f"{' (ref ' + f['reference_range'] + ')' if f.get('reference_range') else ''}")
    return "\n".join(lines) + "\n"


def write_extra_facts(ctx, scenario_id: str, person_id: str, extra: list[dict]) -> list[str]:
    written: list[str] = []
    run = new_run_id("scenario")
    for draw in extra or []:
        authored = _date(draw["authored_at"])
        received = _date(draw.get("received_at")) or authored + timedelta(hours=17)
        doc, _ = ctx.rawstore.put(
            _doc_text(scenario_id, draw), patient_id=person_id, doc_type=draw.get("doc_type", "lab_report"),
            authored_at=authored, authored_precision="day", source="synthetic", synthetic=True, licence="synthetic",
            received_at=received,
        )
        facts = []
        for e in draw["facts"]:
            concept = ctx.registry.get(e["concept"])
            if concept is None:
                raise ValueError(f"scenario {scenario_id}: unknown concept {e['concept']}")
            kind = FactKind(e.get("kind") or concept.kind.value)
            value, unit = e.get("value"), e.get("unit")
            flags: list[str] = []
            ov = ou = None
            if kind == FactKind.MEASUREMENT:
                n = units.normalize(concept.concept_id, value, unit, concept.canonical_unit)
                value, unit, ov, ou, flags = n.value, n.unit, n.original_value, n.original_unit, n.flags
            vf = _date(e["valid_from"]) if "valid_from" in e else (authored if kind != FactKind.DEMOGRAPHIC else None)
            facts.append(build_fact(
                patient_id=person_id, concept_id=concept.concept_id, kind=kind, assertion=e.get("assertion", "present"),
                value=value, unit=unit, original_value=ov, original_unit=ou, reference_range=e.get("reference_range"),
                valid_from=vf, valid_to=_date(e.get("valid_to")), valid_precision=e.get("precision", "day"),
                recorded_at=received, doc_id=doc.doc_id, extractor=WRITER, run_id=run,
                label_role=concept.label_role, schema_version=ctx.registry.version, subject=e.get("subject", "patient"),
                relation=e.get("relation"), flags=flags, attributes=dict(e.get("attributes") or {}),
            ))
        res = commit(ctx, doc, facts, at=received, embed=False)
        written += res.facts_written
    return written


def load_scenario(ctx, scenario_id: str, patient_id: str | None = None) -> dict[str, Any]:
    """Load the scenario's Part 1 fixture (provisional concepts included) and its extra facts.
    Returns {id, person_id, run_at (datetime), expectations, spec}."""
    spec = load_spec(scenario_id)
    person = patient_id or spec.get("person_id") or spec.get("patient") or scenario_id
    if spec.get("patient"):
        load_patient(ctx, spec["patient"], patient_id=person, provisional=True)
    write_extra_facts(ctx, scenario_id, person, spec.get("extra_facts") or [])
    run_at: datetime = _date(spec["run_at"])
    return {"id": spec.get("id", scenario_id), "person_id": person, "run_at": run_at,
            "expectations": spec.get("expectations") or {}, "spec": spec}
