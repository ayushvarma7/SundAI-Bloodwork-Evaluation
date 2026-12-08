"""Loads and validates all Part 2 configuration and builds the dynamic enums (designdoc2 P2-1).

Fails loudly (ConfigError) on bad configuration. Warnings (for example a rule that can never fire because a
variable is unmapped) are collected in Config.warnings. Rules are loaded through the rules track's own loader,
located by config/rules_track.yaml (ADR P2-001).
"""
from __future__ import annotations

import csv
import hashlib
import importlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import jsonschema
import yaml

from accum import config as p1config
from accum import units
from accum.llm_router import ProfileError, resolve_profile
from accum.registry.ops import SEED_PATH

PROJECT_ROOT = p1config.PROJECT_ROOT
CONFIG_DIR = PROJECT_ROOT / "config"
START_PRIORITIES = ["urgent", "high", "moderate", "routine"]
START_RETEST_DAYS = [7, 14, 21, 30, 84, 180, 365, 1095]
FACT_KINDS_FOR_NEEDS = ["measurement", "state", "event", "reported", "demographic", "genotype"]


class ConfigError(ValueError):
    pass


def _yaml(p: Path) -> Any:
    try:
        return yaml.safe_load(p.read_text())
    except yaml.YAMLError as ex:
        raise ConfigError(f"{p.name}: invalid YAML: {ex}") from None


def _validate(data: Any, schema_name: str, where: str, cfg_dir: Path) -> None:
    schema = json.loads((cfg_dir / "schemas" / schema_name).read_text())
    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as ex:
        path = "/".join(str(x) for x in ex.absolute_path)
        raise ConfigError(f"{where}: {ex.message}" + (f" (at {path})" if path else "")) from None


def _import(ref: str) -> Any:
    mod, _, attr = ref.partition(":")
    return getattr(importlib.import_module(mod), attr)


def seed_canonical_units() -> dict[str, str | None]:
    data = yaml.safe_load(Path(SEED_PATH).read_text())
    return {c["concept_id"]: c.get("canonical_unit") for c in data["concepts"]}


@dataclass
class RulesBinding:
    load: Callable[..., list]
    evaluate: Callable[..., list]
    check: Callable[[str], set]
    check_error: type
    rules_dir: Path
    protected_paths: list[Path]


@dataclass
class Config:
    dir: Path
    binding: RulesBinding
    rule_objs: list
    rules: list[dict]
    PRIORITIES: list[str]
    RETEST_DAYS: list[int]
    ACTION_TYPES: list[str]
    families: dict[str, str]
    incompatible: set[frozenset]
    unknown_family: str
    target_aliases: dict[str, dict]
    alias_index: dict[str, str]
    doctors: dict[str, Any]
    seats: dict
    triage: dict
    budget: dict
    models: dict
    consolidation: dict
    trigger: dict
    loop: dict
    delivery: dict
    test_costs: dict
    sensitive: dict
    cards_cfg: dict
    variables: dict
    biovariation: dict[str, dict]
    cards: dict[str, dict]
    banned: dict[str, list[str]]
    hpo_annotations: Path
    config_versions: dict[str, str]
    warnings: list[str] = field(default_factory=list)
    vocab_queue: list[dict] = field(default_factory=list)
    draft_schema: dict = field(default_factory=dict)
    rule_variables: dict[str, set] = field(default_factory=dict)

    # ------------------------------------------------------------------ vocabulary helpers

    def family(self, action_type: str) -> str:
        return self.families.get(action_type, self.unknown_family)

    def normalize_target(self, target: str | None) -> str:
        if target is None:
            return ""
        t = str(target).strip().lower().replace(" ", "_").replace("-", "_")
        if t == "*":
            return "*"
        return self.alias_index.get(t, t)

    def priority_rank(self, p: str | None) -> int:
        """0 = most urgent."""
        return self.PRIORITIES.index(p) if p in self.PRIORITIES else len(self.PRIORITIES)

    def retest_index(self, d: int | None) -> int | None:
        return self.RETEST_DAYS.index(d) if d in self.RETEST_DAYS else None

    def for_llm_track(self) -> "LLMTrackConfig":
        """Everything the LLM track may see: no rules, no rule variables (Q1)."""
        return LLMTrackConfig(
            dir=self.dir, PRIORITIES=list(self.PRIORITIES), RETEST_DAYS=list(self.RETEST_DAYS),
            ACTION_TYPES=list(self.ACTION_TYPES), families=dict(self.families), incompatible=set(self.incompatible),
            unknown_family=self.unknown_family, target_aliases=dict(self.target_aliases),
            alias_index=dict(self.alias_index), doctors=dict(self.doctors), seats=self.seats, triage=self.triage,
            budget=self.budget, models=self.models, loop=self.loop, test_costs=self.test_costs,
            sensitive=self.sensitive, biovariation=self.biovariation, cards=self.cards, banned=self.banned,
            hpo_annotations=self.hpo_annotations, draft_schema=self.draft_schema,
            config_versions=dict(self.config_versions),
        )


@dataclass
class LLMTrackConfig:
    dir: Path
    PRIORITIES: list[str]
    RETEST_DAYS: list[int]
    ACTION_TYPES: list[str]
    families: dict[str, str]
    incompatible: set[frozenset]
    unknown_family: str
    target_aliases: dict[str, dict]
    alias_index: dict[str, str]
    doctors: dict[str, Any]
    seats: dict
    triage: dict
    budget: dict
    models: dict
    loop: dict
    test_costs: dict
    sensitive: dict
    biovariation: dict[str, dict]
    cards: dict[str, dict]
    banned: dict[str, list[str]]
    hpo_annotations: Path
    draft_schema: dict
    config_versions: dict[str, str]

    family = Config.family
    normalize_target = Config.normalize_target
    priority_rank = Config.priority_rank
    retest_index = Config.retest_index


# ----------------------------------------------------------------------------- pieces


def load_binding(cfg_dir: Path, rules_dir: str | Path | None = None) -> RulesBinding:
    b = _yaml(cfg_dir / "rules_track.yaml")
    rd = Path(rules_dir) if rules_dir else p1config.resolve_path(b["rules_dir"])
    return RulesBinding(
        load=_import(b["loader"]), evaluate=_import(b["evaluator"]), check=_import(b["checker"]),
        check_error=_import(b["checker_error"]), rules_dir=rd,
        protected_paths=[p1config.resolve_path(p) for p in b.get("protected_paths", [])],
    )


def load_biovariation(path: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with open(path, newline="") as f:
        reader = csv.DictReader(r for r in f if not r.startswith("#"))
        for i, row in enumerate(reader, start=2):
            src = (row.get("source") or "").strip()
            if not src:
                raise ConfigError(f"{path.name} line {i}: biological-variation row {row.get('concept_id')} has no source")
            try:
                out[row["concept_id"].strip()] = {"cv_i": float(row["cv_i"]), "cv_a": float(row["cv_a"]), "source": src}
            except (TypeError, ValueError):
                raise ConfigError(f"{path.name} line {i}: cv_i and cv_a must be numbers") from None
    return out


def load_banned(path: Path) -> dict[str, list[str]]:
    out = {"all": [], "wellness": []}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("wellness:"):
            out["wellness"].append(line.split(":", 1)[1].strip().lower())
        else:
            out["all"].append(line.lower())
    return out


def file_hashes(paths: list[Path], root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(set(paths)):
        try:
            key = str(p.relative_to(root))
        except ValueError:
            key = str(p)
        out[key] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    return out


def check_variable_units(variables: dict, canonical: dict[str, str | None]) -> None:
    """V7: every concept-based variable's unit has a conversion path from Part 1's canonical unit."""
    for name, spec in variables.items():
        if "concept" not in spec or "unit" not in spec:
            continue
        cid, want = spec["concept"], spec["unit"]
        have = canonical.get(cid)
        if have is None:
            raise ConfigError(f"variables.yaml: {name}: concept {cid} has no canonical unit in the Part 1 registry")
        if units.ucum(want) == have or want == have:
            continue
        try:
            units.convert(cid, 1.0, have, want)
        except ValueError:
            raise ConfigError(f"variables.yaml: {name}: no conversion path {cid} {have} -> {want}") from None


def draft_schema(priorities: list[str], retest_days: list[int], action_types: list[str]) -> dict:
    cites = {"type": "array", "items": {"type": "string"}}
    wl_item = {"type": "object", "required": ["text", "cites"], "additionalProperties": False,
               "properties": {"text": {"type": "string"}, "cites": cites}}
    wl_list = {"type": "array", "items": wl_item, "maxItems": 3}
    return {
        "type": "object", "additionalProperties": False,
        "required": ["draft_nonce", "doctor_id", "hypotheses", "actions", "needs", "blind_spots", "wellness"],
        "properties": {
            "draft_nonce": {"type": "string"},
            "doctor_id": {"type": "string"},
            "hypotheses": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["hid", "name", "codes", "bucket", "for", "against", "cant_miss", "why"],
                "properties": {
                    "hid": {"type": "string"}, "name": {"type": "string"},
                    "codes": {"type": "object", "additionalProperties": False, "required": ["hpo", "icd10"],
                              "properties": {"hpo": {"type": "array", "items": {"type": "string"}},
                                             "icd10": {"type": ["string", "null"]}}},
                    "bucket": {"type": "string", "enum": ["likely", "possible", "consider"]},
                    "for": cites, "against": cites, "cant_miss": {"type": "boolean"}, "why": {"type": "string"}}}},
            "actions": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["aid", "action_type", "target", "target_detail", "priority", "retest_days", "why",
                             "cites", "supports"],
                "properties": {
                    "aid": {"type": "string"},
                    "action_type": {"type": "string", "enum": list(action_types)},
                    "target": {"type": "string"}, "target_detail": {"type": ["string", "null"]},
                    "priority": {"type": "string", "enum": list(priorities)},
                    "retest_days": {"type": ["integer", "null"], "enum": [*retest_days, None]},
                    "why": {"type": "string"}, "cites": cites, "supports": cites}}},
            "needs": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["field", "kind", "description", "why"],
                "properties": {"field": {"type": "string"}, "kind": {"type": "string", "enum": FACT_KINDS_FOR_NEEDS},
                               "description": {"type": "string"}, "why": {"type": "string"}}}},
            "blind_spots": {"type": "array", "items": {"type": "string"}},
            "wellness": {"anyOf": [{"type": "null"}, {
                "type": "object", "additionalProperties": False, "required": ["going_well", "watching", "work_on"],
                "properties": {"going_well": wl_list, "watching": wl_list, "work_on": wl_list}}]},
        },
    }


def persona_schema(base: dict, caps: dict[str, int]) -> dict:
    """The draft schema with this persona's output caps (validation only; the API schema has no maxItems)."""
    s = json.loads(json.dumps(base))
    s["properties"]["hypotheses"]["maxItems"] = caps["max_hypotheses"]
    s["properties"]["actions"]["maxItems"] = caps["max_actions"]
    s["properties"]["needs"]["maxItems"] = caps["max_needs"]
    return s


def api_schema(schema: dict) -> dict:
    """Strip keywords structured outputs may not accept (length/count limits); code validates them instead."""
    drop = {"maxItems", "minItems", "maxLength", "minLength", "pattern", "minimum", "maximum"}

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items() if k not in drop}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x

    return walk(schema)


# ----------------------------------------------------------------------------- main entry


def load_config(config_dir: str | Path | None = None, *, rules_dir: str | Path | None = None,
                variables_path: str | Path | None = None, vocab_registry=None) -> Config:
    from act.context.cards import load_cards
    from act.contracts import DoctorPersona
    from act.llm_track.blocks import BLOCK_NAMES, is_block

    cfg_dir = Path(config_dir) if config_dir else CONFIG_DIR
    used: list[Path] = []

    def y(name: str) -> Any:
        p = cfg_dir / name
        if not p.exists():
            raise ConfigError(f"missing configuration file {name}")
        used.append(p)
        return _yaml(p)

    binding = load_binding(cfg_dir, rules_dir)
    used.append(cfg_dir / "rules_track.yaml")
    rule_objs = binding.load(binding.rules_dir)
    rules = [r.to_dict() for r in rule_objs]
    used += [p for p in sorted(binding.rules_dir.glob("*")) if p.is_file()]

    # dynamic enums
    pri = list(START_PRIORITIES) + sorted({r["priority"] for r in rules} - set(START_PRIORITIES))
    rd = sorted(set(START_RETEST_DAYS) | {r["retest_days"] for r in rules if r["retest_days"] is not None})
    ext = y("vocab/action_types_ext.yaml")["action_types"]
    ats: list[str] = []
    for a in [*(a for r in rules for a in r["action_types"]), *ext]:
        if a not in ats:
            ats.append(a)

    fam_cfg = y("vocab/action_families.yaml")
    _validate(fam_cfg, "families.schema.json", "vocab/action_families.yaml", cfg_dir)
    families = {a: fam for fam, members in fam_cfg["families"].items() for a in members}
    incompatible = {frozenset(p) for p in fam_cfg["incompatible"]}
    aliases = y("vocab/target_aliases.yaml") or {}
    vocab_queue: list[dict] = []

    if vocab_registry is not None:
        for p in vocab_registry.active():
            if p["kind"] == "action_type":
                if p["value"] not in ats:
                    ats.append(p["value"])
                if p.get("family"):
                    families.setdefault(p["value"], p["family"])
            elif p["kind"] == "target_alias":
                aliases.setdefault(p["value"], {"aliases": p.get("aliases", [])})

    for r in rules:
        for a in r["action_types"]:
            if a not in families and not any(q["value"] == a for q in vocab_queue):
                vocab_queue.append({"kind": "action_type", "value": a, "source": f"rule:{r['rule_id']}",
                                    "reason": "action type not in action_families.yaml"})

    alias_index: dict[str, str] = {}
    for canon, spec in aliases.items():
        alias_index[canon] = canon
        for a in (spec or {}).get("aliases", []) or []:
            alias_index[str(a).lower()] = canon

    # doctors, seats, triage, budget, models
    doctors: dict[str, DoctorPersona] = {}
    for p in sorted((cfg_dir / "doctors").glob("*.yaml")):
        used.append(p)
        data = _yaml(p)
        _validate(data, "doctor.schema.json", f"doctors/{p.name}", cfg_dir)
        for b in data["lens"]:
            if not is_block(b):
                raise ConfigError(f"doctors/{p.name}: persona {data['doctor_id']} names unknown lens block '{b}' "
                                  f"(known: {', '.join(sorted(BLOCK_NAMES))}, cards:<domain>)")
        doctors[data["doctor_id"]] = DoctorPersona(**data)
    seats = y("seats.yaml")
    _validate(seats, "seats.schema.json", "seats.yaml", cfg_dir)
    for s in seats["seats"]:
        for c in s["candidates"]:
            if c["doctor"] not in doctors:
                raise ConfigError(f"seats.yaml: seat {s['seat']} names unknown doctor '{c['doctor']}'")
    triage = y("triage.yaml")
    _validate(triage, "triage.schema.json", "triage.yaml", cfg_dir)
    budget = y("budget.yaml")
    _validate(budget, "budget.schema.json", "budget.yaml", cfg_dir)
    models = y("models.yaml")
    _validate(models, "models.schema.json", "models.yaml", cfg_dir)
    for d in doctors.values():
        if d.model_tier not in models["tiers"]:
            raise ConfigError(f"doctor {d.doctor_id}: unknown model tier {d.model_tier}")
    # every model profile must resolve with all three tiers; then the active one (A2A_LLM_PROFILE or `profile:`)
    try:
        for pname in sorted(set(models.get("profiles") or {}) | {"claude"}):
            resolve_profile(models, pname, required_tiers=("cheap", "doctor", "adjudicator"))
        resolve_profile(models, required_tiers=("cheap", "doctor", "adjudicator"))
    except ProfileError as ex:
        raise ConfigError(f"models.yaml: {ex}") from ex

    # variables
    vpath = Path(variables_path) if variables_path else cfg_dir / "variables.yaml"
    used.append(vpath)
    variables = _yaml(vpath) or {}
    _validate(variables, "variables.schema.json", vpath.name, cfg_dir)
    for name, spec in variables.items():
        if spec.get("map"):
            mp = (vpath.parent / spec["map"])
            if not mp.exists():
                mp = cfg_dir / spec["map"]
            used.append(mp)
    check_variable_units(variables, seed_canonical_units())

    warnings: list[str] = []
    rule_vars: dict[str, set] = {}
    for r in rules:
        names = set(binding.check(r["trigger_expr"]))
        rule_vars[r["rule_id"]] = names
        for v in sorted(names - set(variables)):
            warnings.append(f"rule {r['rule_id']} can never fire: variable {v} unmapped")

    # cards, biovariation, banned phrases, sensitive terms
    cards_cfg = y("cards.yaml")
    sensitive = y("sensitive_terms.yaml")
    banned_path = cfg_dir / "vocab" / "banned_phrases.txt"
    used.append(banned_path)
    banned = load_banned(banned_path)
    card_files = sorted((cfg_dir / "cards").rglob("*.yaml"))
    used += card_files
    cards = load_cards(card_files, cfg_dir, banned_terms=banned["all"], sensitive_terms=sensitive.get("values", []),
                       max_words=int(cards_cfg.get("max_words", 60)))
    bio_path = cfg_dir / "biovariation.csv"
    used.append(bio_path)
    biovariation = load_biovariation(bio_path)

    other = ["consolidation.yaml", "trigger.yaml", "loop.yaml", "delivery.yaml", "test_costs.yaml"]
    loaded = {n: y(n) for n in other}
    prompts = sorted((cfg_dir / "prompts").glob("*.md"))
    used += prompts
    hpo = cfg_dir / "hpo_annotations_subset.tsv"
    if hpo.exists():
        used.append(hpo)
    used += sorted((cfg_dir / "schemas").glob("*.json"))

    cfg = Config(
        dir=cfg_dir, binding=binding, rule_objs=rule_objs, rules=rules, PRIORITIES=pri, RETEST_DAYS=rd,
        ACTION_TYPES=ats, families=families, incompatible=incompatible,
        unknown_family=fam_cfg.get("unknown_family", "unknown"), target_aliases=aliases, alias_index=alias_index,
        doctors=doctors, seats=seats, triage=triage, budget=budget, models=models,
        consolidation=loaded["consolidation.yaml"], trigger=loaded["trigger.yaml"], loop=loaded["loop.yaml"],
        delivery=loaded["delivery.yaml"], test_costs=loaded["test_costs.yaml"], sensitive=sensitive,
        cards_cfg=cards_cfg, variables=variables, biovariation=biovariation, cards=cards, banned=banned,
        hpo_annotations=hpo, config_versions=file_hashes(used, PROJECT_ROOT), warnings=warnings,
        vocab_queue=vocab_queue, draft_schema=draft_schema(pri, rd, ats), rule_variables=rule_vars,
    )
    if vocab_registry is not None:
        vocab_registry.sync_queue(cfg.vocab_queue)
    return cfg


def retest_step_distance(cfg, a: int | None, b: int | None) -> float:
    ia, ib = cfg.retest_index(a), cfg.retest_index(b)
    if ia is None or ib is None:
        return 0.0 if a == b else math.inf
    return abs(ia - ib)
