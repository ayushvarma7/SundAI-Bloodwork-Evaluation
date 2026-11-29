"""Variable builder: snapshot slice -> exactly the variables the rules expect (designdoc2 P2-2).

* Units: converted from Part 1's canonical unit to the unit the rule expects (Part 1 units.py). Never unconverted.
* Window: the latest value inside window_days of valid_at; otherwise missing (value None).
* Draw groups: for variables sharing a draw_group, the most recent draw (raw document) containing any of them is
  used, and the others are taken only from that same draw; otherwise missing.
* Derived variables: named, versioned functions below. status needs_signoff until the rules team confirms.
* Sensitive variables (use: rules_only) are built for the adapter only and never reach an LLM block.
* Provenance: every value records its fact ids and draw id.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from accum import units
from accum.models import utc
from act.contracts import VariableValue

DERIVATION_VERSIONS = {"age_years": 1, "egfr_ckd_epi_2021": 1, "bmi": 1, "fib4": 1, "from_facts": 1}
INFERRED = {"hypothesis", "plan", "question", "imputed"}


def _num(f: dict) -> float | None:
    v = f.get("value")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _when(f: dict) -> datetime | None:
    return utc(f["valid_from"]) if f.get("valid_from") else None


def _convert(concept: str, value: float, have: str | None, want: str | None) -> float:
    if not want or not have or units.ucum(want) == have or want == have:
        return value
    return units.convert(concept, value, have, want)


class VariableBuilder:
    def __init__(self, variables_cfg: dict, cfg_dir: Path):
        self.spec = variables_cfg
        self.cfg_dir = Path(cfg_dir)
        self._maps: dict[str, dict] = {}

    # ------------------------------------------------------------------ helpers

    def _evidence(self, facts: list[dict]) -> list[dict]:
        return [f for f in facts if f.get("kind") not in INFERRED and f.get("assertion") == "present"]

    def _candidates(self, facts: list[dict], spec: dict, at: datetime) -> list[dict]:
        lo = at - timedelta(days=int(spec.get("window_days", 36500)))
        out = []
        for f in facts:
            if f["concept_id"] != spec["concept"] or _num(f) is None:
                continue
            w = _when(f)
            if w is None or not (lo <= w <= at):
                continue
            ok = True
            for k, want in (spec.get("where") or {}).items():
                have = (f.get("attributes") or {}).get(k)
                if have is None or bool(have) != bool(want):
                    ok = False
            if ok:
                out.append(f)
        return sorted(out, key=lambda f: (_when(f), f["fact_id"]))

    def _value(self, name: str, spec: dict, f: dict | None, sensitive=False) -> VariableValue:
        if f is None:
            return VariableValue(name=name, value=None, unit=spec.get("unit"), status=spec.get("status"),
                                 sensitive=sensitive)
        v = _convert(spec["concept"], _num(f), f.get("unit"), spec.get("unit"))
        return VariableValue(name=name, value=round(v, 4), unit=spec.get("unit"), fact_ids=[f["fact_id"]],
                             observed_at=_when(f), draw_id=f["provenance"]["doc_id"], status=spec.get("status"),
                             sensitive=sensitive)

    def _latest(self, facts, concept, at, window_days=365, unit=None) -> tuple[float | None, dict | None]:
        spec = {"concept": concept, "window_days": window_days}
        c = self._candidates(facts, spec, at)
        if not c:
            return None, None
        f = c[-1]
        return _convert(concept, _num(f), f.get("unit"), unit), f

    # ------------------------------------------------------------------ derived

    def _age(self, facts: list[dict], at: datetime) -> tuple[float | None, list[str]]:
        for f in facts:
            if f["concept_id"] == "c.age" and _num(f) is not None:
                return _num(f), [f["fact_id"]]
        for f in facts:
            if f["concept_id"] == "c.date_of_birth" and f.get("value"):
                try:
                    return round((at - utc(str(f["value"]))).days / 365.25, 2), [f["fact_id"]]
                except ValueError:
                    pass
        return None, []

    def _sex(self, facts: list[dict]) -> tuple[str | None, list[str]]:
        for f in facts:
            if f["concept_id"] == "c.sex" and f.get("value"):
                return str(f["value"]).lower(), [f["fact_id"]]
        return None, []

    def derived(self, name: str, spec: dict, facts: list[dict], at: datetime) -> VariableValue:
        kind = spec["derived"]
        base = dict(name=name, derived=True, status=spec.get("status"), unit=spec.get("unit"))
        if kind == "age_years":
            a, ids = self._age(facts, at)
            return VariableValue(**base, value=a, fact_ids=ids)
        if kind == "egfr_ckd_epi_2021":
            # CKD-EPI 2021 creatinine equation, without a race coefficient (Inker et al., NEJM 2021).
            scr, f = self._latest(facts, "c.creatinine", at, spec.get("window_days", 365), "mg/dL")
            a, aid = self._age(facts, at)
            sex, sid = self._sex(facts)
            if scr is None or a is None or sex not in ("male", "female"):
                return VariableValue(**base, value=None)
            k, alpha = (0.7, -0.241) if sex == "female" else (0.9, -0.302)
            e = 142 * min(scr / k, 1) ** alpha * max(scr / k, 1) ** -1.200 * 0.9938 ** a * (1.012 if sex == "female" else 1)
            return VariableValue(**base, value=round(e, 1), fact_ids=[f["fact_id"], *aid, *sid], observed_at=_when(f),
                                 draw_id=f["provenance"]["doc_id"])
        if kind == "bmi":
            w, fw = self._latest(facts, "c.body_weight", at, spec.get("window_days", 365), "kg")
            h, fh = self._latest(facts, "c.body_height", at, 3650, "cm")
            if w is None or h is None or h <= 0:
                return VariableValue(**base, value=None)
            return VariableValue(**base, value=round(w / (h / 100) ** 2, 1), fact_ids=[fw["fact_id"], fh["fact_id"]],
                                 observed_at=_when(fw))
        if kind == "fib4":
            a, aid = self._age(facts, at)
            draws: dict[str, dict[str, dict]] = {}
            for cid in ("c.ast", "c.alt", "c.platelets"):
                for f in self._candidates(facts, {"concept": cid, "window_days": spec.get("window_days", 365)}, at):
                    draws.setdefault(f["provenance"]["doc_id"], {})[cid] = f
            full = [(max(_when(x) for x in d.values()), doc, d) for doc, d in draws.items() if len(d) == 3]
            if a is None or not full:
                return VariableValue(**base, value=None)
            _, doc, d = max(full, key=lambda t: (t[0], t[1]))
            ast, alt, plt = (_num(d["c.ast"]), _num(d["c.alt"]), _num(d["c.platelets"]))
            if not alt or not plt:
                return VariableValue(**base, value=None)
            val = a * ast / (plt * math.sqrt(alt))
            return VariableValue(**base, value=round(val, 2), fact_ids=[*aid, *(x["fact_id"] for x in d.values())],
                                 draw_id=doc, observed_at=_when(d["c.ast"]))
        if kind == "from_facts":
            for cond in spec.get("any", []):
                for f in facts:
                    if f["concept_id"] != cond["concept"]:
                        continue
                    if cond.get("kind") and f.get("kind") != cond["kind"]:
                        continue
                    if cond.get("assertion") and f.get("assertion") != cond["assertion"]:
                        continue
                    if cond.get("item_in"):
                        name_v = (f.get("value") or {}).get("name") if isinstance(f.get("value"), dict) else f.get("value")
                        if str(name_v or "").strip().lower() not in {x.lower() for x in cond["item_in"]}:
                            continue
                    return VariableValue(**base, value=True, fact_ids=[f["fact_id"]], observed_at=_when(f))
            return VariableValue(**base, value=False)
        raise ValueError(f"unknown derivation {kind}")

    def _mapped(self, name: str, spec: dict, facts: list[dict]) -> VariableValue:
        if spec["map"] not in self._maps:
            p = self.cfg_dir / spec["map"]
            self._maps[spec["map"]] = yaml.safe_load(p.read_text())
        true_values = {x.lower() for x in self._maps[spec["map"]].get("true_values", [])}
        for f in facts:
            if f["concept_id"] == spec["concept"] and f.get("value") is not None:
                return VariableValue(name=name, value=str(f["value"]).lower() in true_values, fact_ids=[f["fact_id"]],
                                     sensitive=bool(spec.get("sensitive")), status=spec.get("status"))
        return VariableValue(name=name, value=None, sensitive=bool(spec.get("sensitive")), status=spec.get("status"))

    # ------------------------------------------------------------------ main

    def build(self, facts: list[dict], valid_at: datetime) -> dict[str, VariableValue]:
        at = utc(valid_at)
        ev = self._evidence(facts)
        out: dict[str, VariableValue] = {}
        groups: dict[str, list[str]] = {}
        for name, spec in self.spec.items():
            if spec.get("draw_group") and "concept" in spec:
                groups.setdefault(spec["draw_group"], []).append(name)
        # draw groups: most recent draw containing any member, then every member only from that draw
        for group, names in groups.items():
            cands = {n: self._candidates(ev, self.spec[n], at) for n in names}
            pool = [f for fs in cands.values() for f in fs]
            if not pool:
                for n in names:
                    out[n] = self._value(n, self.spec[n], None)
                continue
            last = max(pool, key=lambda f: (_when(f), f["provenance"]["doc_id"]))
            draw = last["provenance"]["doc_id"]
            for n in names:
                same = [f for f in cands[n] if f["provenance"]["doc_id"] == draw]
                out[n] = self._value(n, self.spec[n], same[-1] if same else None)
        for name, spec in self.spec.items():
            if name in out:
                continue
            if "derived" in spec:
                out[name] = self.derived(name, spec, ev, at)
            elif spec.get("map"):
                out[name] = self._mapped(name, spec, ev)
            else:
                c = self._candidates(ev, spec, at)
                out[name] = self._value(name, spec, c[-1] if c else None, sensitive=bool(spec.get("sensitive")))
        return out


def env_of(variables: dict[str, VariableValue]) -> dict[str, Any]:
    return {n: v.value for n, v in variables.items()}
