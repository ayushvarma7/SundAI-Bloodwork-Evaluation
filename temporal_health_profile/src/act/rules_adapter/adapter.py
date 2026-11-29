"""Rules adapter: call the existing rules engine on the snapshot's variables and wrap what fires (P2-2).

The rules track is consumed only: rules are evaluated by its own entry point (config/rules_track.yaml) and
every RuleDef is carried verbatim. This module never imports the LLM track (section 9.1).
"""
from __future__ import annotations

from act.contracts import FiredRule, RulesResult, Snapshot, VariableValue
from accum.models import now_utc
from act.rules_adapter.variables import env_of


class RulesAdapter:
    def __init__(self, cfg):
        self.cfg = cfg

    def run(self, snapshot: Snapshot) -> RulesResult:
        env = env_of(snapshot.variables)
        fired_objs = self.cfg.binding.evaluate(self.cfg.rule_objs, env)
        now = now_utc()
        fired: list[FiredRule] = []
        for r in fired_objs:
            rd = r.to_dict()
            refs = self.cfg.rule_variables.get(rd["rule_id"]) or set(self.cfg.binding.check(rd["trigger_expr"]))
            inputs = {n: snapshot.variables.get(n) or VariableValue(name=n, value=None) for n in sorted(refs)}
            fired.append(FiredRule(
                rule=rd, snapshot_id=snapshot.snapshot_id, evaluated_at=now, inputs=inputs,
                urgent=rd["priority"] == "urgent",
                unmapped_variables=sorted(n for n in refs if n not in self.cfg.variables),
            ))
        return RulesResult(fired=fired, evaluated_rule_ids=[r["rule_id"] for r in self.cfg.rules],
                           warnings=list(self.cfg.warnings))
