"""Scripted fake model (designdoc2 section 10.3). Same interface as the real client; zero tokens; deterministic.

Scripts (YAML or dict) map (role, doctor_id, pass_no, prompt_contains) to a canned response or a behavior:

    rules:
      - match: {role: doctor, doctor_id: steward}
        behavior: invalid_json            # invalid_json | flip_each_pass | cite_unknown_fact |
                                          # reraise_ruled_out | deference_without_citation | drop_all
        times: 2                          # optional: how many calls this rule answers
      - match: {role: doctor, doctor_id: coach}
        respond: {...}                    # template; see placeholders below
      - match: {role: doctor, doctor_id: coach}
        respond_cycle: [{...}, {...}]     # the n-th call this rule answers gets respond_cycle[n % len]

Placeholders inside a `respond` template (test double only; the real model sees only the prompt text):
  "${nonce}"            the nonce in this prompt
  "${doctor_id}"        the doctor's id
  "${f:c.alt}"          the alias of the newest fact of that concept in this prompt's manifest
  "${fs:c.ferritin}"    as a list element: expands to every alias of that concept in the manifest
  "${card:<id>}"        "card:<id>"
Final adjudicator responses may use {route_all: {route, reason, fields, applicability_reason, cites, only_type}}
(scripts can't know conflict ids). Panel adjudicator decisions may name a variant by selector instead of its random label:
  {key: test:alt, choose: drop}  or  {key: none:alt, choose_where: {action_type: no_action}}

Unmatched calls get a neutral default per role (an empty draft, keep, no violations, show_both, ...).
Every prompt is recorded in `self.calls` for the isolation and sensitivity scans.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import yaml

from act.llm.client import LLMRequest, LLMResult, estimate_tokens


class FakeLLM:
    def __init__(self, script: dict | str | Path | None = None, model: str = "fake-model"):
        if isinstance(script, (str, Path)):
            script = yaml.safe_load(Path(script).read_text())
        self.script = script or {}
        self.rules = [dict(r, _used=0) for r in self.script.get("rules", [])]
        self.model = model
        self.calls: list[dict] = []
        self._counters: dict[str, int] = {}
        self.network_calls = 0

    # ------------------------------------------------------------------ matching

    def _match(self, req: LLMRequest) -> dict | None:
        text = req.text()
        for r in self.rules:
            m = r.get("match", {})
            if "times" in r and r["_used"] >= int(r["times"]):
                continue
            if "role" in m and m["role"] != req.role:
                continue
            if "doctor_id" in m and m["doctor_id"] != req.meta.get("doctor_id"):
                continue
            if "pass_no" in m and int(m["pass_no"]) != int(req.meta.get("pass_no", 0)):
                continue
            if "prompt_contains" in m and m["prompt_contains"] not in text:
                continue
            r["_used"] += 1
            return r
        return None

    # ------------------------------------------------------------------ templating

    def _aliases(self, req: LLMRequest, concept: str) -> list[str]:
        facts = req.meta.get("manifest_facts") or {}
        hits = [(v.get("valid_from") or "", a) for a, v in facts.items() if v.get("concept_id") == concept]
        return [a for _, a in sorted(hits)]

    def _sub(self, x: Any, req: LLMRequest) -> Any:
        if isinstance(x, dict):
            return {k: self._sub(v, req) for k, v in x.items()}
        if isinstance(x, list):
            out = []
            for v in x:
                if isinstance(v, str) and v.startswith("${fs:"):
                    out += self._aliases(req, v[5:-1])
                else:
                    out.append(self._sub(v, req))
            return out
        if isinstance(x, str):
            if x == "${nonce}":
                return req.meta.get("nonce")
            if x == "${doctor_id}":
                return req.meta.get("doctor_id")
            if x.startswith("${f:"):
                al = self._aliases(req, x[4:-1])
                return al[-1] if al else "f0"
            if x.startswith("${card:"):
                return "card:" + x[7:-1]
        return x

    # ------------------------------------------------------------------ defaults per role

    def _default(self, req: LLMRequest) -> dict:
        meta = req.meta
        if req.role == "doctor":
            mode = meta.get("mode")
            return {"draft_nonce": meta.get("nonce"), "doctor_id": meta.get("doctor_id"), "hypotheses": [],
                    "actions": [], "needs": [], "blind_spots": [],
                    "wellness": ({"going_well": [], "watching": [], "work_on": []} if mode in ("wellness", "mixed") else None)}
        if req.role == "reask":
            return {"decision": "keep", "cites": [], "why": "no change"}
        if req.role == "panel_adjudicator":
            return {"decisions": [{"key": d["key"], "choose": d["variants"][0]["label"], "reason": "default",
                                   "cites": []} for d in meta.get("disputed", [])],
                    "person_text": [{"key": k, "text": "Please talk this through with your clinician."}
                                    for k in meta.get("final_keys", [])],
                    "test_likelihoods": []}
        if req.role == "critic":
            return {"violations": []}
        if req.role == "patch":
            out = []
            for it in meta.get("items", []):
                new = dict(it)
                new["person_text"] = "Please talk this through with your clinician."
                if "retest_days" in new and meta.get("retest_days") and new["retest_days"] not in meta["retest_days"]:
                    new["retest_days"] = None
                out.append(new)
            return {"replacements": out}
        if req.role == "quick_pass":
            panel = meta.get("panel_aliases") or list((meta.get("manifest_facts") or {}))[:1]
            cites = panel[:1]
            return {"wellness": {"going_well": [{"text": "Recent results are within the laboratory reference ranges.",
                                                 "cites": cites}], "watching": [], "work_on": []},
                    "actions": [{"aid": "a1", "action_type": "monitor", "target": "routine_checkup",
                                 "target_detail": None, "priority": "routine", "retest_days": 365,
                                 "why": "results in range", "cites": cites, "supports": [],
                                 "person_text": "Keep up your routine and recheck at your yearly visit."}]}
        if req.role == "final_adjudicator":
            return {"routes": [{"conflict_id": c["conflict_id"], "route": "show_both", "reason": "default",
                                "fields": [], "applicability_reason": None, "cites": []}
                               for c in meta.get("conflicts", [])]}
        if req.role == "rule_candidate":
            return {"trigger_expr": meta.get("default_expr", "missing(x)"), "why": "default"}
        return {}

    # ------------------------------------------------------------------ behaviors

    def _behave(self, name: str, req: LLMRequest) -> dict | None:
        key = f"{name}:{req.meta.get('doctor_id')}"
        n = self._counters.get(key, 0)
        self._counters[key] = n + 1
        if name == "invalid_json":
            return None
        if name == "cite_unknown_fact":
            d = self._default(req)
            d["actions"] = [{"aid": "a1", "action_type": "monitor", "target": "follow_up", "target_detail": None,
                             "priority": "routine", "retest_days": 365, "why": "x", "cites": ["f999"], "supports": []}]
            return d
        if name == "flip_each_pass":
            cites = req.meta.get("new_cites") or []
            return {"decision": "change", "cites": cites[:1] or ["f1"], "why": f"flip {n}"}
        if name == "deference_without_citation":
            return {"decision": "change", "cites": list(req.meta.get("own_cites") or []), "why": "defer"}
        if name == "drop_all":
            return {"decisions": [{"key": d["key"], "choose": "drop", "reason": "drop", "cites": []}
                                  for d in req.meta.get("disputed", [])],
                    "person_text": [{"key": k, "text": "Talk with your clinician."} for k in req.meta.get("final_keys", [])],
                    "test_likelihoods": []}
        if name == "reraise_ruled_out":
            d = self._default(req)
            ro = req.meta.get("ruled_out") or []
            if ro:
                d["hypotheses"] = [{"hid": "h1", "name": ro[0]["name"], "codes": {"hpo": [], "icd10": None},
                                    "bucket": "consider", "for": list(ro[0].get("old_cites", [])), "against": [],
                                    "cant_miss": False, "why": "re-raised"}]
            return d
        raise ValueError(f"unknown fake behavior {name}")

    def _resolve_choices(self, data: dict, req: LLMRequest) -> dict:
        if req.role == "final_adjudicator" and "route_all" in data:
            # scripts can't know conflict ids (content hashes): {route_all: {route, reason, ...}} routes every
            # open conflict the same way; `only_type` restricts it to one conflict type (others: show_both)
            spec = data.pop("route_all")
            routes = []
            for c in req.meta.get("conflicts", []):
                hit = spec.get("only_type") in (None, c.get("type"))
                routes.append({"conflict_id": c["conflict_id"], "route": spec["route"] if hit else "show_both",
                               "reason": spec.get("reason", "scripted"), "fields": list(spec.get("fields") or []),
                               "applicability_reason": spec.get("applicability_reason"),
                               "cites": list(spec.get("cites") or [])})
            data["routes"] = routes
            return data
        if req.role != "panel_adjudicator":
            return data
        disputed = {d["key"]: d for d in req.meta.get("disputed", [])}
        for dec in data.get("decisions", []):
            d = disputed.get(dec.get("key"))
            if d is None:
                continue
            if "choose_where" in dec:
                want = dec.pop("choose_where")
                hit = next((v for v in d["variants"] if all(v.get(k) == x for k, x in want.items())), None)
                dec["choose"] = hit["label"] if hit else "drop"
            dec.setdefault("reason", "scripted")
            dec.setdefault("cites", [])
        keys = {pt["key"] for pt in data.get("person_text", [])}
        data.setdefault("person_text", [])
        for k in req.meta.get("final_keys", []):
            if k not in keys:
                data["person_text"].append({"key": k, "text": "Please talk this through with your clinician."})
        data.setdefault("test_likelihoods", [])
        return data

    # ------------------------------------------------------------------ entry point

    def call(self, req: LLMRequest) -> LLMResult:
        rule = self._match(req)
        if rule is None:
            data = self._default(req)
        elif "behavior" in rule:
            data = self._behave(rule["behavior"], req)
        else:
            if "respond_cycle" in rule:   # the n-th call this rule answers gets respond_cycle[n % len]
                tmpl = rule["respond_cycle"][(rule["_used"] - 1) % len(rule["respond_cycle"])]
            else:
                tmpl = rule["respond"]
            data = self._sub(copy.deepcopy(tmpl), req)
            data = self._resolve_choices(data, req)
        raw = json.dumps(data) if data is not None else "{not valid json"
        usage = {"input_tokens": estimate_tokens(req.text()), "output_tokens": estimate_tokens(raw),
                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "estimated": True}
        self.calls.append({"role": req.role, "doctor_id": req.meta.get("doctor_id"), "pass_no": req.meta.get("pass_no", 0),
                           "system": req.system, "blocks": list(req.blocks), "meta": req.meta, "response": raw})
        return LLMResult(data=copy.deepcopy(data), model=self.model, usage=usage, raw=raw,
                         error=None if data is not None else "invalid_json")
